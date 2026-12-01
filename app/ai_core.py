# ================================================================
#  ai_core.py — طبقة Google Gemini المشتركة
#  ─────────────────────────────────────────────────────────────
#  • generate(): نص عادي أو JSON بمخطط محدد (لتوليد الأسئلة).
#  • قراءة ملفات PDF مباشرة (inline) — Gemini يقرأ النص والصور الممسوحة.
#  • tts(): تحويل نص إلى صوت (WAV، أو OGG إن توفّر ffmpeg).
#  • جلب ملف الدرس من تيليغرام مع ذاكرة مؤقتة صغيرة.
# ================================================================

import io
import re
import json
import wave
import base64
import shutil
import asyncio
import logging
from collections import OrderedDict

import httpx

from . import config

log = logging.getLogger(__name__)

API = "https://generativelanguage.googleapis.com/v1beta/models"
TTS_MODEL = config.clean_env("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts")
TTS_VOICE = config.clean_env("GEMINI_TTS_VOICE", "Kore")
MAX_PDF_BYTES = 18 * 1024 * 1024   # حد الطلب الواحد في Gemini 20MB

_http: httpx.AsyncClient | None = None


def client() -> httpx.AsyncClient:
    global _http
    if _http is None:
        _http = httpx.AsyncClient(timeout=120)
    return _http


def set_client(c: httpx.AsyncClient):
    """للاختبارات."""
    global _http
    _http = c


class AIError(Exception):
    """خطأ برسالة جاهزة للعرض على الطالب."""


def enabled() -> bool:
    return bool(config.GEMINI_API_KEY)


async def _post(model: str, body: dict) -> dict:
    if not enabled():
        raise AIError("⚠️ المساعد الذكي غير مفعّل بعد (يلزم ضبط GEMINI_API_KEY في Render).")
    url = f"{API}/{model}:generateContent"
    headers = {"x-goog-api-key": config.GEMINI_API_KEY}
    try:
        r = await client().post(url, json=body, headers=headers)
        data = r.json()
        gc = body.get("generationConfig", {})
        if r.status_code == 400 and "thinking" in str(data).lower() and "thinkingConfig" in gc:
            gc.pop("thinkingConfig", None)
            r = await client().post(url, json=body, headers=headers)
            data = r.json()
    except httpx.TimeoutException:
        raise AIError("⚠️ تأخر الرد، حاول مجدداً.")
    except Exception as e:
        log.warning("gemini error: %s", e)
        raise AIError("⚠️ تعذّر الاتصال بالمساعد، حاول بعد قليل.")
    if r.status_code == 429:
        raise AIError("⚠️ المساعد مشغول حالياً (تجاوز الحد المجاني المؤقت). حاول بعد دقيقة.")
    if r.status_code == 413:
        raise AIError("⚠️ الملف كبير جداً على المساعد.")
    if r.status_code != 200:
        log.warning("gemini %s: %s", r.status_code, str(data)[:500])
        raise AIError("⚠️ حدث خطأ في المساعد، حاول مجدداً.")
    return data


def _candidate(data: dict) -> dict:
    cands = data.get("candidates") or []
    if not cands:
        log.warning("gemini no candidates: %s", str(data)[:300])
        if (data.get("promptFeedback") or {}).get("blockReason"):
            raise AIError("⚠️ لم أستطع الإجابة عن هذا. أعد الصياغة من فضلك.")
        raise AIError("⚠️ لم أستطع تكوين إجابة، حاول مجدداً.")
    return cands[0]


def pdf_part(data: bytes, mime="application/pdf") -> dict:
    return {"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}}


async def generate(contents: list[dict], *, system: str | None = None, temperature=0.3,
                   max_tokens=2048, schema: dict | None = None, model: str | None = None):
    """يعيد نصاً، أو كائناً بايثونياً إن مُرّر schema (JSON)."""
    gc = {"temperature": temperature, "maxOutputTokens": max_tokens,
          "thinkingConfig": {"thinkingBudget": 0}}
    if schema:
        gc["responseMimeType"] = "application/json"
        gc["responseSchema"] = schema
    body = {"contents": contents, "generationConfig": gc}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    c = _candidate(await _post(model or config.GEMINI_MODEL, body))
    text = "".join(p.get("text", "") for p in (c.get("content") or {}).get("parts", []))
    if not text.strip():
        raise AIError("⚠️ لم أستطع تكوين إجابة، حاول مجدداً.")
    if schema:
        try:
            return json.loads(text)
        except Exception:
            m = re.search(r"[\[{].*[\]}]", text, re.S)
            if m:
                try:
                    return json.loads(m.group(0))
                except Exception:
                    pass
            log.warning("bad json from gemini: %s", text[:300])
            raise AIError("⚠️ لم ينجح التوليد هذه المرة، حاول مجدداً.")
    if c.get("finishReason") == "MAX_TOKENS":
        text += "\n\n…(الإجابة طويلة — اطلب «أكمل» للمتابعة)"
    return text


# ────────────────────────────────────────────────────────────────
#  توليد أسئلة اختيار من متعدد (JSON مضمون الشكل)
# ────────────────────────────────────────────────────────────────

QUIZ_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "q": {"type": "STRING"},
            "choices": {"type": "ARRAY", "items": {"type": "STRING"}},
            "answer": {"type": "INTEGER"},
            "explain": {"type": "STRING"},
        },
        "required": ["q", "choices", "answer", "explain"],
    },
}


def clean_quiz(items) -> list[dict]:
    """يتحقق من صحة الأسئلة المولّدة ويستبعد المعيب منها."""
    out = []
    for it in items if isinstance(items, list) else []:
        try:
            q = str(it["q"]).strip()[:300]
            ch = [str(c).strip()[:60] for c in it["choices"] if str(c).strip()][:6]
            a = int(it["answer"])
        except Exception:
            continue
        if not q or not 2 <= len(ch) <= 6 or not 0 <= a < len(ch) or len(set(ch)) != len(ch):
            continue
        out.append({"q": q, "choices": ch, "answer": a, "points": 2,
                    "explain": str(it.get("explain", "")).strip()[:400]})
    return out


# ────────────────────────────────────────────────────────────────
#  تحويل النص إلى صوت
# ────────────────────────────────────────────────────────────────

async def tts(text: str) -> tuple[bytes, str]:
    """يعيد (البيانات، النوع) حيث النوع 'ogg' أو 'wav'."""
    body = {
        "contents": [{"parts": [{"text": text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": TTS_VOICE}}},
        },
    }
    c = _candidate(await _post(TTS_MODEL, body))
    part = next((p for p in (c.get("content") or {}).get("parts", []) if "inlineData" in p or "inline_data" in p), None)
    if not part:
        raise AIError("⚠️ تعذّر توليد الصوت الآن.")
    inline = part.get("inlineData") or part.get("inline_data")
    pcm = base64.b64decode(inline["data"])
    m = re.search(r"rate=(\d+)", inline.get("mimeType") or inline.get("mime_type") or "")
    rate = int(m.group(1)) if m else 24000
    ogg = await _pcm_to_ogg(pcm, rate)
    if ogg:
        return ogg, "ogg"
    return pcm_to_wav(pcm, rate), "wav"


def pcm_to_wav(pcm: bytes, rate: int) -> bytes:
    bio = io.BytesIO()
    with wave.open(bio, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return bio.getvalue()


async def _pcm_to_ogg(pcm: bytes, rate: int) -> bytes | None:
    """OGG/Opus أصغر بكثير ويظهر كرسالة صوتية — إن كان ffmpeg متوفراً."""
    if not shutil.which("ffmpeg"):
        return None
    try:
        p = await asyncio.create_subprocess_exec(
            "ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0",
            "-c:a", "libopus", "-b:a", "32k", "-f", "ogg", "pipe:1",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, _ = await asyncio.wait_for(p.communicate(pcm), timeout=60)
        return out if p.returncode == 0 and out else None
    except Exception as e:
        log.warning("ffmpeg failed: %s", e)
        return None


# ────────────────────────────────────────────────────────────────
#  جلب ملف الدرس من تيليغرام (ذاكرة مؤقتة ≈ 80MB)
# ────────────────────────────────────────────────────────────────

_files: "OrderedDict[str, tuple[bytes, str]]" = OrderedDict()
_files_size = 0
_FILES_MAX = 80 * 1024 * 1024
_SUPPORTED = {".pdf": "application/pdf", ".txt": "text/plain"}


async def fetch_lesson_file(bot, file_id: str) -> tuple[bytes, str]:
    """يعيد (البيانات، النوع). يرفع AIError برسالة واضحة عند عدم الدعم."""
    global _files_size
    if file_id in _files:
        _files.move_to_end(file_id)
        return _files[file_id]
    try:
        f = await bot.get_file(file_id)
    except Exception as e:
        msg = str(e).lower()
        if "too big" in msg:
            raise AIError("⚠️ الملف أكبر من 20MB، لا يستطيع البوت تنزيله لقراءته.")
        log.warning("get_file failed: %s", e)
        raise AIError("⚠️ تعذّر جلب ملف الدرس.")
    path = (f.file_path or "").lower()
    ext = path[path.rfind("."):] if "." in path else ""
    mime = _SUPPORTED.get(ext)
    if not mime:
        raise AIError("⚠️ المساعد يقرأ ملفات PDF فقط، وهذا الملف من نوع آخر.")
    if f.file_size and f.file_size > MAX_PDF_BYTES:
        raise AIError("⚠️ الملف كبير جداً على المساعد (أكثر من 18MB).")
    data = bytes(await f.download_as_bytearray())
    _files[file_id] = (data, mime)
    _files_size += len(data)
    while _files_size > _FILES_MAX and len(_files) > 1:
        _, (old, _m) = _files.popitem(last=False)
        _files_size -= len(old)
    return data, mime

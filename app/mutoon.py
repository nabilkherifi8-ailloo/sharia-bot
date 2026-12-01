# ================================================================
#  mutoon.py — المتون: تحميل النصوص، وحفظ تقدّم الطالب
#  ─────────────────────────────────────────────────────────────
#  • المتون المدمجة: ملفات نصية في app/data/mutoon (منقولة من
#    المكتبة الشاملة مع ذكر المصدر في رأس كل ملف).
#  • متون يضيفها المشرف بلصق نصها (تُحفظ في قاعدة البيانات).
#  • النظم: كل بيت سطر، والشطران بينهما «…». النثر: كل جملة سطر.
#    السطر الذي يبدأ بـ ## عنوان باب.
# ================================================================

import os
import re
import json
import asyncio
import difflib
from dataclasses import dataclass, field as dc_field

from .storage import store
from .ui import normalize_ar

DATA_DIR = os.path.join(os.path.dirname(__file__), "data", "mutoon")
BUILTIN = [("bq", "bayquniyya"), ("hy", "haiyya"), ("rh", "rahbiyya"), ("aj", "ajurrumiyya")]
SEP = " … "


@dataclass
class Matn:
    id: str
    title: str
    author: str = ""
    subject: str = ""
    type: str = "nazm"            # nazm | nathr
    source: str = ""
    note: str = ""
    units: list = dc_field(default_factory=list)      # نص كل بيت/جملة
    sections: list = dc_field(default_factory=list)   # [(العنوان، رقم أول وحدة)]
    custom: bool = False

    @property
    def is_nazm(self):
        return self.type == "nazm"

    def section_of(self, i: int) -> str:
        title = ""
        for t, start in self.sections:
            if start <= i:
                title = t
        return title

    def halves(self, i: int) -> tuple[str, str]:
        u = self.units[i]
        if SEP.strip() in u:
            a, b = u.split(SEP.strip(), 1)
            return a.strip(), b.strip()
        return u, ""


def parse_text(text: str, meta: dict | None = None) -> Matn:
    meta = dict(meta or {})
    units, sections = [], []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#") and not line.startswith("##"):
            m = re.match(r"#(\w+):\s*(.*)", line)
            if m:
                meta.setdefault(m.group(1), m.group(2).strip())
            continue
        if line.startswith("##"):
            sections.append((line.lstrip("#").strip(), len(units)))
            continue
        # توحيد فاصل الشطرين: … أو ... أو *** أو ٭ أو تبويب
        line = re.sub(r"\s*(?:…|\.\.\.|\*\*\*|٭|\t)\s*", SEP, line, count=1)
        units.append(line)
    kind = meta.get("type") or ("nazm" if units and sum(SEP in u for u in units) > len(units) / 2 else "nathr")
    return Matn(id=meta.get("id", ""), title=meta.get("title", "متن"), author=meta.get("author", ""),
                subject=meta.get("field", ""), type=kind, source=meta.get("source", ""),
                note=meta.get("note", ""), units=units, sections=sections)


_builtin: dict[str, Matn] = {}


def _load_builtin():
    if _builtin:
        return
    for mid, fname in BUILTIN:
        path = os.path.join(DATA_DIR, f"{fname}.txt")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                m = parse_text(f.read(), {"id": mid})
            _builtin[mid] = m


def K_CUSTOM(): return store.k("mutoon", "custom")
def K_PROG(uid): return store.k("mtn", uid)


_custom_cache: dict | None = None
_lock = asyncio.Lock()


async def _custom() -> dict:
    global _custom_cache
    if _custom_cache is None:
        _custom_cache = await store.get_json(K_CUSTOM(), {}) or {}
    return _custom_cache


async def all_matns() -> list[Matn]:
    _load_builtin()
    out = list(_builtin.values())
    for mid, d in (await _custom()).items():
        m = parse_text(d["text"], {"id": mid, "title": d["title"], "author": d.get("author", "")})
        m.custom = True
        out.append(m)
    return out


async def get(mid: str) -> Matn | None:
    _load_builtin()
    if mid in _builtin:
        return _builtin[mid]
    d = (await _custom()).get(mid)
    if not d:
        return None
    m = parse_text(d["text"], {"id": mid, "title": d["title"], "author": d.get("author", "")})
    m.custom = True
    return m


async def add_custom(title: str, text: str, author: str = "") -> str:
    async with _lock:
        c = await _custom()
        n = 1
        while f"c{n}" in c:
            n += 1
        mid = f"c{n}"
        c[mid] = {"title": title[:80], "author": author[:80], "text": text}
        await store.set_json(K_CUSTOM(), c)
    return mid


async def delete_custom(mid: str):
    async with _lock:
        c = await _custom()
        c.pop(mid, None)
        await store.set_json(K_CUSTOM(), c)


def reset_cache():
    global _custom_cache
    _custom_cache = None


# ────────────────────────────────────────────────────────────────
#  تقدّم الطالب: {"m": [المحفوظ], "r": [للمراجعة], "pos": موضع الحفظ}
# ────────────────────────────────────────────────────────────────

async def progress(uid: int, mid: str) -> dict:
    raw = await store.hget(K_PROG(uid), mid)
    try:
        p = json.loads(raw) if raw else {}
    except Exception:
        p = {}
    p.setdefault("m", [])
    p.setdefault("r", [])
    p.setdefault("pos", 0)
    return p


async def all_progress(uid: int) -> dict:
    out = {}
    for k, v in (await store.hgetall(K_PROG(uid))).items():
        try:
            out[k] = json.loads(v)
        except Exception:
            pass
    return out


async def save_progress(uid: int, mid: str, p: dict):
    p["m"] = sorted(set(p["m"]))
    p["r"] = sorted(set(p["r"]) - set(p["m"]))
    await store.hset(K_PROG(uid), {mid: json.dumps(p)})


async def grade(uid: int, mid: str, i: int, ok: bool):
    p = await progress(uid, mid)
    if ok:
        p["m"].append(i)
        if i in p["r"]:
            p["r"].remove(i)
    else:
        if i in p["m"]:
            p["m"].remove(i)
        p["r"].append(i)
    await save_progress(uid, mid, p)


async def reset_progress(uid: int, mid: str):
    await store.hdel(K_PROG(uid), mid)


# ────────────────────────────────────────────────────────────────
#  التلميح والمقارنة
# ────────────────────────────────────────────────────────────────

def cue(m: Matn, i: int, words: int = 2) -> str:
    """أول كلمات البيت أو الجملة كتلميح."""
    w = m.units[i].replace(SEP.strip(), " ").split()
    n = words if m.is_nazm else 3
    return " ".join(w[:n]) + " …"


def prompt_and_answer(m: Matn, i: int) -> tuple[str, str]:
    """للتسميع الكتابي: (ما يُعرض، ما يُنتظر كتابته)."""
    if m.is_nazm:
        a, b = m.halves(i)
        if b:
            return a, b
    words = m.units[i].split()
    k = max(1, len(words) * 2 // 5)
    return " ".join(words[:k]), " ".join(words[k:])


def similarity(expected: str, got: str) -> float:
    a, b = normalize_ar(expected), normalize_ar(got)
    if not a:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def diff_hint(expected: str, got: str) -> str:
    """الكلمات الناقصة أو الخاطئة (بعد التطبيع)."""
    ew, gw = normalize_ar(expected).split(), normalize_ar(got).split()
    missing = [w for w in ew if w not in gw]
    return "، ".join(missing[:6])

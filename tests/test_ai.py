"""اختبار مزايا المرحلة الرابعة (المساعد داخل الدرس) بخادم Gemini وهمي.

التشغيل:  python -m tests.test_ai
"""

import os
import sys
import json
import base64
import asyncio

os.environ["BOT_TOKEN"] = "123456:TEST"
os.environ["GEMINI_API_KEY"] = "test-key"
os.environ.pop("UPSTASH_REDIS_REST_URL", None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx  # noqa: E402

from tests.fake_telegram import FakeTelegram  # noqa: E402
from tests.test_e2e import (send, click, check, failures, seed_old, buttons_of, validate_calls,  # noqa: E402
                            errors_reported, STUDENT, STUDENT2, OWNER)
from app import config, catalog, users, content, ai_core  # noqa: E402
from app.storage import store  # noqa: E402
from app.handlers import post_init, ai_lesson  # noqa: E402
import bot as bot_module  # noqa: E402

QUIZ_JSON = [
    {"q": "ما حكم الوضوء لصحة الصلاة؟", "choices": ["سنة", "فرض", "مستحب", "مباح"], "answer": 1, "explain": "آية المائدة (ص 2)"},
    {"q": "كم فرائض الوضوء عند المالكية؟", "choices": ["4", "7", "6", "10"], "answer": 1, "explain": "ص 3"},
    {"q": "النية محلها", "choices": ["القلب", "اللسان", "اليد", "العين"], "answer": 0, "explain": ""},
    {"q": "سؤال معيب", "choices": ["أ", "أ"], "answer": 5, "explain": ""},          # يجب أن يُستبعد
    {"q": "الدلك في الوضوء", "choices": ["فرض", "سنة", "مكروه", "حرام"], "answer": 0, "explain": "ص 4"},
]


class FakeGemini:
    def __init__(self):
        self.requests = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append((str(request.url), body, request.headers.get("x-goog-api-key")))
        gc = body.get("generationConfig", {})
        if gc.get("responseModalities") == ["AUDIO"]:
            pcm = b"\x00\x00" * 2400  # 0.1 ثانية صمت
            part = {"inlineData": {"mimeType": "audio/L16;codec=pcm;rate=24000",
                                   "data": base64.b64encode(pcm).decode()}}
        elif gc.get("responseMimeType") == "application/json":
            part = {"text": json.dumps(QUIZ_JSON, ensure_ascii=False)}
        else:
            part = {"text": "**الفكرة العامة:** الطهارة شرط لصحة الصلاة (ص 1).\n- فرائض الوضوء سبع\n- *الدلك* فرض عند المالكية"}
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [part]}, "finishReason": "STOP"}]})

    def calls(self):
        return len(self.requests)


async def main():
    from app.handlers import religious

    async def fake_fetch(idx):
        return None
    religious.fetch_times = fake_fetch
    config.GEMINI_API_KEY = "test-key"
    gem = FakeGemini()
    ai_core.set_client(httpx.AsyncClient(transport=httpx.MockTransport(gem)))

    fake = FakeTelegram()
    app = bot_module.build_app(request=fake, get_updates_request=fake, updater=None)
    await seed_old()
    await app.initialize()
    await post_init(app)
    await app.start()

    les = next(l for l in catalog.all_lessons() if l.get("file") == "FILE_A")
    lid = les["id"]

    print("\n🤖 زر المساعد تحت الدرس")
    fake.reset()
    await click(app, STUDENT, f"L:{lid}")
    doc = next(p for a, p in fake.calls if a == "sendDocument")
    check(f"X:m:{lid}" in buttons_of(doc), "زر المساعد يظهر تحت ملف PDF")
    url_les = next(l for l in catalog.all_lessons() if l.get("url"))
    fake.reset()
    await click(app, STUDENT, f"L:{url_les['id']}")
    check(not any(d.startswith("X:") for a, p in fake.calls for d in buttons_of(p)), "لا يظهر للروابط")
    await click(app, STUDENT, f"X:m:{lid}")
    check("المساعد في هذا الدرس" in fake.sent_to(STUDENT)[-1]["text"], "قائمة أدوات الدرس")

    print("\n📝 الملخص")
    fake.reset()
    n0 = gem.calls()
    await click(app, STUDENT, f"X:s:{lid}")
    url, body, key = gem.requests[-1]
    check(gem.calls() == n0 + 1, "طلب واحد إلى Gemini")
    check(key == "test-key" and "generateContent" in url, "المفتاح في الترويسة لا في الرابط")
    pdf = body["contents"][0]["parts"][0].get("inline_data", {})
    check(pdf.get("mime_type") == "application/pdf" and base64.b64decode(pdf["data"]).startswith(b"%PDF"),
          "ملف الدرس أُرفق بالطلب")
    out = fake.sent_to(STUDENT)[-1]["text"]
    check("ملخص الدرس" in out and "<b>الفكرة العامة:</b>" in out, "الملخص وصل بتنسيق HTML")
    await click(app, STUDENT2, f"X:s:{lid}")
    check(gem.calls() == n0 + 1, "الطالب الثاني أخذ الملخص من الذاكرة دون طلب جديد")

    print("\n❓ اسأل عن الدرس")
    fake.reset()
    await click(app, STUDENT, f"X:q:{lid}")
    await send(app, STUDENT, "ما حكم الدلك؟")
    _, body, _ = gem.requests[-1]
    check("systemInstruction" in body and "inline_data" in body["contents"][0]["parts"][0], "السؤال مع الملف وتعليمات الإجابة")
    check(any("الفكرة العامة" in (p.get("text") or "") for p in fake.sent_to(STUDENT)), "وصلت الإجابة")
    await send(app, STUDENT, "وما دليله؟")
    _, body, _ = gem.requests[-1]
    roles = [c["role"] for c in body["contents"]]
    check(roles == ["user", "model", "user"], f"السؤال المتابِع يحمل السياق ({roles})")
    check("inline_data" in body["contents"][0]["parts"][0] and
          all("inline_data" not in p for c in body["contents"][1:] for p in c["parts"]),
          "الملف مرفق مرة واحدة فقط في أول المحادثة")
    await click(app, STUDENT, "home")

    print("\n🎯 اختبر فهمك")
    fake.reset()
    n0 = gem.calls()
    p0 = await users.points_of(STUDENT)
    await click(app, STUDENT, f"X:t:{lid}")
    check(gem.calls() == n0 + 1, "توليد الأسئلة بطلب واحد")
    _, body, _ = gem.requests[-1]
    check(body["generationConfig"].get("responseMimeType") == "application/json"
          and "responseSchema" in body["generationConfig"], "طلب JSON بمخطط محدد")
    cached = await store.get_json(ai_lesson.K_QUIZ(lid))
    check(len(cached) == 4, f"السؤال المعيب استُبعد ({len(cached)} من 5)")
    right = 0
    for _ in range(len(cached)):
        qmsg = fake.last_markup_msg(STUDENT)
        opts = [d for d in buttons_of(qmsg) if d.startswith("X:qa:")]
        i = int(opts[0].split(":")[2])
        it = cached[context_order(app, STUDENT)[i]]
        pick = next(d for d in opts if int(d.split(":")[3]) == it["answer"])
        await click(app, STUDENT, pick)
        right += 1
        await click(app, STUDENT, next(d for d in buttons_of(fake.last_markup_msg(STUDENT)) if d.startswith("X:qn:")))
    final = fake.last_markup_msg(STUDENT)["text"]
    check("4/4" in final, f"النتيجة صحيحة: {final[:40]}")
    check(await users.points_of(STUDENT) == p0 + 4, "نقاط المحاولة الأولى احتُسبت")
    n0 = gem.calls()
    await click(app, STUDENT, f"X:t:{lid}")
    check(gem.calls() == n0, "المحاولة الثانية من الذاكرة")
    p1 = await users.points_of(STUDENT)
    qmsg = fake.last_markup_msg(STUDENT)
    await click(app, STUDENT, next(d for d in buttons_of(qmsg) if d.startswith("X:qa:")))
    old = next(d for d in buttons_of(qmsg) if d.startswith("X:qa:"))
    await click(app, STUDENT, old)  # ضغطة مكررة على نفس السؤال
    check(await users.points_of(STUDENT) == p1, "لا نقاط في المحاولة الثانية ولا احتساب مكرر")
    await click(app, STUDENT, next(d for d in buttons_of(fake.last_markup_msg(STUDENT)) if d.startswith("X:qn:")))
    await click(app, STUDENT, next(d for d in buttons_of(fake.last_markup_msg(STUDENT)) if d.startswith("X:qx:")))
    check("النتيجة" in fake.last_markup_msg(STUDENT)["text"], "الإنهاء المبكر يعرض النتيجة")

    print("\n🎧 الاستماع")
    fake.reset()
    n0 = gem.calls()
    await click(app, STUDENT, f"X:a:{lid}")
    check(gem.calls() == n0 + 1, "طلب صوت واحد (الملخص من الذاكرة)")
    _, body, _ = gem.requests[-1]
    check(body["generationConfig"]["responseModalities"] == ["AUDIO"], "طلب صوت")
    check("*" not in body["contents"][0]["parts"][0]["text"], "رموز التنسيق أُزيلت من النص المقروء")
    check(any(a == "sendVoice" for a, _ in fake.calls), "أُرسل كرسالة صوتية OGG (ffmpeg متوفر)")
    fake.reset()
    await click(app, STUDENT2, f"X:a:{lid}")
    check(gem.calls() == n0 + 1, "الطالب الثاني أخذ الصوت المحفوظ دون توليد")
    vp = next(p for a, p in fake.calls if a == "sendVoice")
    check(str(vp.get("voice", "")).startswith("VOICE"), "أُرسل بمعرّف تيليغرام المحفوظ")
    # دون ffmpeg: WAV
    les2 = next(l for l in catalog.all_lessons() if l.get("file") == "FILE_B")
    import shutil as _sh
    orig = _sh.which
    _sh.which = lambda name: None
    fake.reset()
    await click(app, STUDENT, f"X:a:{les2['id']}")
    _sh.which = orig
    d = next((p for a, p in fake.calls if a == "sendDocument"), None)
    check(d is not None, "دون ffmpeg يُرسل ملف WAV")
    check((await store.get(ai_lesson.K_TTS(les2["id"]))).startswith("doc:"), "ومعرّفه محفوظ")

    print("\n⚠️ الحالات الحدّية")
    xls = await catalog.add_lesson(les["subj"], "جدول", file_id="XLSFILE")
    fake.reset()
    await click(app, STUDENT, f"X:s:{xls}")
    check(any("PDF فقط" in (p.get("text") or "") for p in fake.sent_to(STUDENT)), "ملف غير PDF: رسالة واضحة")
    config.AI_DAILY_LIMIT = 0
    fake.reset()
    les3 = next(l for l in catalog.all_lessons() if l.get("file") == "FILE_C")
    await click(app, STUDENT2, f"X:s:{les3['id']}")
    check(any("الحد اليومي" in (p.get("text") or "") for p in fake.sent_to(STUDENT2)), "الحد اليومي يُطبَّق على التوليد الجديد")
    fake.reset()
    await click(app, STUDENT2, f"X:s:{lid}")
    check(any("ملخص الدرس" in (p.get("text") or "") for p in fake.sent_to(STUDENT2)), "والمحفوظ متاح رغم الحد")
    config.AI_DAILY_LIMIT = 25

    print("\n🧠 حلّل أخطائي")
    qs = await content.quiz_items()
    for q in qs[:3]:
        await users.review_wrong(STUDENT, q["id"])
    fake.reset()
    await click(app, STUDENT, "Q:menu")
    check("X:an" in buttons_of(fake.sent_to(STUDENT)[-1]), "الزر يظهر في قائمة الاختبارات")
    await click(app, STUDENT, "X:an")
    _, body, _ = gem.requests[-1]
    prompt = body["contents"][0]["parts"][0]["text"]
    check(qs[0]["q"] in prompt and "الصحيح" in prompt, "الأسئلة الخاطئة وأجوبتها أُرسلت للتحليل")
    check(any("تحليل أخطائك" in (p.get("text") or "") for p in fake.sent_to(STUDENT)), "وصل التحليل")

    print("\n🛠️ المشرف: توليد أسئلة للبنك")
    fake.reset()
    await click(app, OWNER, f"A:l:{lid}")
    check(f"A:gq:{lid}" in buttons_of(fake.sent_to(OWNER)[-1]), "زر التوليد في صفحة الدرس")
    n_bank = len(await content.quiz_items())
    await click(app, OWNER, f"A:gq:{lid}")
    preview = fake.last_markup_msg(OWNER)
    check("A:gqa" in buttons_of(preview) and "✅" in preview["text"], "معاينة الأسئلة قبل الإضافة")
    await click(app, OWNER, "A:gqa")
    bank = await content.quiz_items()
    check(len(bank) == n_bank + 4 and all(q.get("subj") == les["subj"] for q in bank[-4:]),
          "أُضيفت 4 أسئلة مربوطة بمادة الدرس")
    await click(app, OWNER, f"A:gq:{lid}")
    fake.reset()
    await click(app, OWNER, "A:gqe")
    code = next(p["text"] for a, p in fake.calls if a == "sendMessage" and "<code>" in (p.get("text") or ""))
    check("+ فرض" in code, "صيغة التعديل جاهزة للنسخ")
    import html as _html
    await send(app, OWNER, _html.unescape(code.replace("<code>", "").replace("</code>", "")))
    check(len(await content.quiz_items()) == n_bank + 8, "إرسال النص المعدَّل يضيف الأسئلة")
    await click(app, OWNER, f"A:aic:{lid}")
    check(not await store.exists(ai_lesson.K_SUM(lid)) and not await store.exists(ai_lesson.K_TTS(lid)),
          "مسح ذاكرة المساعد للدرس")
    await click(app, STUDENT, f"A:gq:{lid}")
    check(not any("أسئلة مولّدة" in (p.get("text") or "") for p in fake.sent_to(STUDENT)), "التوليد للمشرف فقط")

    print("\n🔒 دون مفتاح")
    config.GEMINI_API_KEY = ""
    fake.reset()
    await click(app, STUDENT, f"X:s:{lid}")
    check(any("غير مفعّل" in (p.get("text") or "") for p in fake.sent_to(STUDENT)), "رسالة واضحة عند غياب المفتاح")
    config.GEMINI_API_KEY = "test-key"

    probs = validate_calls(fake)
    errs = errors_reported(fake)
    check(not errs, "لا أخطاء غير معالجة" + (f": {errs[0][:300]}" if errs else ""))
    check(not probs, "HTML سليم" + (f": {probs[:2]}" if probs else ""))

    await app.stop()
    await app.shutdown()
    print("\n" + ("✅ كل اختبارات المساعد نجحت" if not failures else f"❌ فشل {len(failures)}:\n- " + "\n- ".join(failures)))
    return 0 if not failures else 1


def context_order(app, uid):
    return app.user_data[uid]["xq"]["order"]


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

"""اختبار شامل من البداية للنهاية بخادم تيليغرام وهمي وتخزين في الذاكرة.

التشغيل:  python -m tests.test_e2e
"""

import os
import sys
import json
import time
import asyncio
import hashlib
import itertools
from datetime import datetime, timedelta
from html.parser import HTMLParser

os.environ["BOT_TOKEN"] = "123456:TEST"
os.environ.pop("UPSTASH_REDIS_REST_URL", None)
os.environ.pop("UPSTASH_REDIS_REST_TOKEN", None)
os.environ.pop("GEMINI_API_KEY", None)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from telegram import Update  # noqa: E402

from tests.fake_telegram import FakeTelegram  # noqa: E402
from app import config, catalog, users, content  # noqa: E402
from app.storage import store  # noqa: E402
from app.handlers import post_init  # noqa: E402
import bot as bot_module  # noqa: E402

OWNER = 1490829295
STUDENT = 111
STUDENT2 = 222
NEWBIE = 333
ADMIN_CHAT = config.ADMIN_CHAT_ID

ids = itertools.count(1)
failures = []


def check(cond, label):
    if cond:
        print(f"  ✅ {label}")
    else:
        print(f"  ❌ {label}")
        failures.append(label)


# ────────────────────────────────────────────────────────────────
#  بناء التحديثات
# ────────────────────────────────────────────────────────────────

def user(uid, name="طالب"):
    return {"id": uid, "is_bot": False, "first_name": name, "username": f"u{uid}"}


def chat(cid):
    return {"id": cid, "type": "private" if cid > 0 else "supergroup", "title": "admins" if cid < 0 else None}


def msg_dict(uid, text=None, cid=None, **extra):
    cid = cid if cid is not None else uid
    m = {"message_id": next(ids) + 50000, "date": int(time.time()), "chat": chat(cid), "from": user(uid)}
    if text is not None:
        m["text"] = text
        if text.startswith("/"):
            cmd = text.split()[0]
            m["entities"] = [{"type": "bot_command", "offset": 0, "length": len(cmd)}]
    m.update(extra)
    return m


async def send(app, uid, text=None, cid=None, **extra):
    u = Update.de_json({"update_id": next(ids), "message": msg_dict(uid, text, cid, **extra)}, app.bot)
    await app.process_update(u)


async def click(app, uid, data, mid=1):
    u = Update.de_json({"update_id": next(ids), "callback_query": {
        "id": str(next(ids)), "from": user(uid), "chat_instance": "ci", "data": data,
        "message": {"message_id": mid, "date": int(time.time()), "chat": chat(uid), "text": "x",
                    "from": user(999000)}}}, app.bot)
    await app.process_update(u)


# ────────────────────────────────────────────────────────────────
#  التحقق من صحة HTML والأزرار في كل ما يُرسل
# ────────────────────────────────────────────────────────────────

ALLOWED = {"b", "i", "u", "s", "code", "pre", "a", "blockquote", "tg-spoiler"}


class TagChecker(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.errors = [], []

    def handle_starttag(self, tag, attrs):
        if tag not in ALLOWED:
            self.errors.append(f"وسم غير مسموح <{tag}>")
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"إغلاق غير متطابق </{tag}>")
        else:
            self.stack.pop()


def validate_calls(fake, start=0):
    problems = []
    for api, p in fake.calls[start:]:
        for field in ("text", "caption"):
            t = p.get(field)
            if isinstance(t, str):
                c = TagChecker()
                c.feed(t)
                c.close()
                errs = c.errors + ([f"وسوم غير مغلقة {c.stack}"] if c.stack else [])
                if errs:
                    problems.append(f"{api}: {errs} :: {t[:120]!r}")
                if len(t) > 4096:
                    problems.append(f"{api}: نص أطول من 4096")
        rm = p.get("reply_markup")
        if rm:
            rm = json.loads(rm) if isinstance(rm, str) else rm
            for row in rm.get("inline_keyboard", []):
                for b in row:
                    cd = b.get("callback_data")
                    if cd is not None and len(cd.encode()) > 64:
                        problems.append(f"callback_data أطول من 64 بايت: {cd}")
                    if not b.get("text"):
                        problems.append("زر بلا نص")
    return problems


def buttons_of(p):
    rm = p.get("reply_markup")
    if not rm:
        return []
    rm = json.loads(rm) if isinstance(rm, str) else rm
    return [b["callback_data"] for row in rm.get("inline_keyboard", []) for b in row
            if b.get("callback_data")]


def errors_reported(fake, start=0):
    return [p.get("text", "") for a, p in fake.calls[start:]
            if a == "sendMessage" and str(p.get("chat_id")) == str(ADMIN_CHAT)
            and "خطأ في البوت" in (p.get("text") or "")]


async def crawl(app, fake, uid, start_data, skip=(), limit=1500):
    """يضغط كل زر يمكن الوصول إليه (بحث بالعرض) ويتأكد من عدم وقوع أخطاء."""
    seen, queue, clicks = set(), list(start_data), 0
    while queue and clicks < limit:
        data = queue.pop(0)
        if data in seen or any(data.startswith(s) for s in skip):
            continue
        if data.startswith("DH:") and sum(int(x) for x in data.split(":")[1:4]) > 1:
            continue  # عداد التسبيح: يكفي اختبار أول ضغطة
        if data.startswith("AZR:") and len(data.split(":")) > 3 and int(data.split(":")[3]) > 1:
            continue  # عداد الأذكار: نكتفي بأول ضغطة لكل ذكر
        seen.add(data)
        before = len(fake.calls)
        await click(app, uid, data)
        clicks += 1
        errs = errors_reported(fake, before)
        if errs:
            failures.append(f"خطأ عند الضغط على {data}: {errs[0][:300]}")
            print(f"  ❌ {data}: {errs[0][:400]}")
        for api, p in fake.calls[before:]:
            if str(p.get("chat_id")) == str(uid):
                for d in buttons_of(p):
                    if d not in seen:
                        queue.append(d)
    return clicks, seen


# ────────────────────────────────────────────────────────────────
#  بيانات قديمة للترحيل
# ────────────────────────────────────────────────────────────────

OLD_TREE = {
    "📗 سنة أولى": {"بدون تخصص": {
        "📘 السداسي الأول": {
            "فقه العبادات 1": [["📄 فقه العبادات 1 - ملف 1", "FILE_A"], ["📄 فقه العبادات 1 - ملف 2", "FILE_B", "📋 ملخص"]],
            "علوم القرآن": [],
        },
        "📙 السداسي الثاني": {"مدخل إلى علوم الحديث": [["علوم الحديث ملف", "https://example.com/x.pdf", "📝 امتحان"]]},
    }},
    "📘 سنة ثانية": {"شعبة أصول الفقه": {"📘 السداسي الأول": {"أصول الفقه 3": [["أصول 3", "FILE_C"]]}},
                     "شعبة أصول الدين": {"📘 السداسي الأول": {"عقيدة 3": []}}},
}


async def seed_old():
    like_key = hashlib.md5("📗 سنة أولى|بدون تخصص|📘 السداسي الأول|فقه العبادات 1|1".encode()).hexdigest()[:10]
    old = {
        "lessons_data.json": OLD_TREE,
        "users.json": [STUDENT, STUDENT2],
        "points.json": {str(STUDENT): {"points": 30, "badges": ["🥉 مجتهد — 10 نقاط"], "last_quiz": None}},
        "profiles.json": {str(STUDENT): {"name": "أحمد <b>", "year": "سنة أولى", "spec": "بدون تخصص"}},
        "notes.json": {str(STUDENT): [{"text": "ملاحظة قديمة *_", "date": "2026-01-01 10:00"}]},
        "likes.json": {like_key: {"count": 1, "users": [str(STUDENT2)]}},
        "quiz_data.json": [
            {"q": "عدد أركان الإسلام؟", "choices": ["3", "4", "5", "6"], "answer": 2, "points": 2},
            {"q": "كم عدد أركان الصلاة؟", "choices": ["10", "12", "14", "8"], "answer": 1, "points": 2},
            {"q": "حكم الوضوء للصلاة؟", "choices": ["سنة", "واجب", "مكروه", "مباح"], "answer": 1, "points": 2},
        ],
        "calendar.json": {"📌 مواعيد الامتحانات": "قريباً", "📖 ورد اليوم": "سورة الكهف"},
        "terms.json": {"المطلق": "ما دل على الماهية بلا قيد", "المقيد": "ما دل عليها مع قيد"},
        "msg_map.json": {"777": STUDENT},
    }
    for k, v in old.items():
        await store.set_json(k, v)


# ────────────────────────────────────────────────────────────────
#  السيناريوهات
# ────────────────────────────────────────────────────────────────

FAKE_TIMES = {"timings": {"Fajr": "06:01", "Sunrise": "07:30", "Dhuhr": "12:40", "Asr": "15:20",
                          "Maghrib": "17:45", "Isha": "19:10"},
              "date": {"hijri": {"day": "10", "month": {"ar": "جمادى الآخرة"}, "year": "1448"}}}


async def main():
    from app.handlers import religious
    if os.environ.get("TEST_REDIS"):
        from tests.redis_backend import RawRedisBackend
        store.b = RawRedisBackend(int(os.environ["TEST_REDIS"]))
        await store.raw("FLUSHDB")
        print(f"🔌 Redis حقيقي على المنفذ {os.environ['TEST_REDIS']}")
    if os.environ.get("TEST_UPSTASH"):
        from tests.upstash_emulator import make_backend
        store.b = make_backend(int(os.environ["TEST_UPSTASH"]))
        await store.raw("FLUSHDB")
        print("🔌 عبر محاكي Upstash REST ← Redis حقيقي")

    async def fake_fetch(idx):
        return FAKE_TIMES
    religious.fetch_times = fake_fetch
    fake = FakeTelegram()
    app = bot_module.build_app(request=fake, get_updates_request=fake, updater=None)
    await seed_old()
    await app.initialize()
    await post_init(app)
    await app.start()

    print("\n📦 الترحيل")
    mig = [p["text"] for a, p in fake.calls if a == "sendMessage" and "ترحيل" in (p.get("text") or "")]
    check(bool(mig), "أُرسل تقرير الترحيل للمشرفين")
    check(catalog.count_lessons() == 4, f"عدد الدروس بعد الترحيل = 4 ({catalog.count_lessons()})")
    les_b = next(l for l in catalog.all_lessons() if l["file"] == "FILE_B") if True else None
    check(les_b["cat"] == "mulakhkhas", "تصنيف الملخص محفوظ")
    url_les = next(l for l in catalog.all_lessons() if l.get("url"))
    check(url_les["cat"] == "imtihan", "الرابط وتصنيف الامتحان محفوظان")
    check(await store.sismember(users.K_LIKES(les_b["id"]), STUDENT2), "الإعجاب القديم انتقل للدرس الصحيح")
    check(await users.points_of(STUDENT) == 30, "النقاط انتقلت")
    prof = await users.profile(STUDENT)
    check(catalog.node(prof.get("year", "")) is not None, "سنة الطالب رُبطت بعقدة الكتالوج")
    check(catalog.node(prof.get("spec", "")) is not None, "تخصص الطالب رُبط")
    check(len(await users.notes(STUDENT)) == 1, "الملاحظات انتقلت")
    qs = await content.quiz_items()
    check(len(qs) == 2 and all("أركان الصلاة" not in q["q"] for q in qs), "أسئلة الكويز الخاطئة صُحّحت")
    check((await content.lookup_message(777))["s"] == STUDENT, "ربط رسائل المشرفين انتقل")
    check(await migrate_again_is_noop(), "الترحيل لا يتكرر")

    print("\n🧑‍🎓 الطالب القديم لا يُعاد له الترحيب")
    await send(app, STUDENT, "/start")
    check("في أي سنة" not in fake.sent_to(STUDENT)[-1]["text"], "الطالب الذي حدّد سنته سابقاً يرى الرئيسية مباشرة")

    print("\n🧑‍🎓 الطالب الجديد (الترحيب)")
    fake.reset()
    await send(app, NEWBIE, "/start")
    first = fake.sent_to(NEWBIE)[-1]
    check("في أي سنة" in first["text"], "يبدأ الترحيب بسؤال السنة")
    year1 = catalog.children("root")[0]
    await click(app, NEWBIE, f"ON:y:{year1['id']}")
    last = fake.sent_to(NEWBIE)[-1]
    check("ولايتك" in last["text"], "تخصص واحد ← يُختار تلقائياً وينتقل للولاية")
    await click(app, NEWBIE, "ON:w:33")
    p = await users.profile(NEWBIE)
    check(p.get("onboarded") == "1" and p.get("wilaya") == "33", "حُفظت الولاية واكتمل الترحيب")
    home = fake.sent_to(NEWBIE)[-1]
    check("📚 دروسي" in json.dumps(home.get("reply_markup"), ensure_ascii=False), "الرئيسية فيها «دروسي»")
    check(NEWBIE in await users.all_users(), "الطالب مسجّل")

    print("\n🕷️ زحف على كل أزرار الطالب")
    fake.reset()
    CRAWLER = 555
    await users.set_profile(CRAWLER, year=prof["year"], spec=prof["spec"], onboarded=1)
    clicks, seen = await crawl(app, fake, CRAWLER, ["home"], skip=("A:",))
    check(clicks > 60 and clicks < 1500, f"ضُغط {clicks} زراً دون أخطاء")
    probs = validate_calls(fake)
    check(not probs, "كل الرسائل HTML صالح وكل الأزرار ضمن 64 بايت" + (f" — {probs[:3]}" if probs else ""))

    print("\n🔍 البحث والدروس")
    fake.reset()
    await send(app, STUDENT, "/search فقه العبادات")
    r = fake.sent_to(STUDENT)[-1]
    check("نتائج" in r["text"] and "L:" in json.dumps(r["reply_markup"]), "البحث يجد الدروس")
    await send(app, STUDENT, "/search الفقة")  # ة/ه تطبيع
    r = fake.sent_to(STUDENT)[-1]
    check("نتائج" in r["text"], "البحث يتجاهل الفرق بين ة و ه")
    lid = les_b["id"]
    dl0 = (await users.downloads()).get(lid, 0)
    await click(app, STUDENT, f"L:{lid}")
    check(any(a == "sendDocument" for a, _ in fake.calls), "فتح الدرس يرسل الملف")
    check((await users.downloads()).get(lid) == dl0 + 1, "عُدّ التحميل")
    check(lid in await users.recent(STUDENT), "أضيف لآخر ما فتح")
    await click(app, STUDENT, f"FV:{lid}")
    check(lid in await users.favs(STUDENT), "أضيف للمفضلة")
    s0 = await users.lesson_social(STUDENT, lid)
    await click(app, STUDENT, f"LK:{lid}")
    s = await users.lesson_social(STUDENT, lid)
    check(s["likes"] == s0["likes"] + 1 and s["liked"], "الإعجاب يعمل")
    await click(app, STUDENT, f"LK:{lid}")
    s = await users.lesson_social(STUDENT, lid)
    check(s["likes"] == s0["likes"] and not s["liked"], "إلغاء الإعجاب يعمل")

    print("\n✍️ الرسائل الحرة ومراسلة المشرفين")
    fake.reset()
    await send(app, STUDENT, "سؤال عن <زكاة> & الفطر")
    opts = fake.sent_to(STUDENT)[-1]
    check("FT:m" in json.dumps(opts["reply_markup"]), "الرسالة الحرة تعرض خيارات")
    await click(app, STUDENT, "FT:m")
    hdr = [p for p in fake.sent_to(ADMIN_CHAT) if "رسالة جديدة" in (p.get("text") or "")]
    check(bool(hdr), "وصلت الرسالة لمجموعة المشرفين")
    header_mid = hdr[-1]["_mid"]
    fake.reset()
    await send(app, OWNER, "وعليكم السلام، الجواب...", cid=ADMIN_CHAT,
               reply_to_message={"message_id": header_mid, "date": int(time.time()), "chat": chat(ADMIN_CHAT)})
    check(any("رد من المشرفين" in (p.get("text") or "") for p in fake.sent_to(STUDENT)), "ردّ المشرف وصل للطالب")
    fake.reset()
    await click(app, STUDENT2, "MSG:ask")
    await send(app, STUDENT2, None, photo=[{"file_id": "P", "file_unique_id": "p", "width": 1, "height": 1}])
    check(any(a == "copyMessage" for a, _ in fake.calls), "الصورة تُحوَّل للمشرفين")

    print("\n🤖 المساعد (دون مفتاح)")
    fake.reset()
    await click(app, STUDENT, "AI:start")
    await send(app, STUDENT, "ما حكم المسح على الخفين؟")
    check(any("غير مفعّل" in (p.get("text") or "") for p in fake.sent_to(STUDENT)), "رسالة واضحة عند غياب المفتاح")

    print("\n📝 الكويز")
    fake.reset()
    await click(app, STUDENT, "Q:start")
    q = fake.sent_to(STUDENT)[-1]
    answers = [d for d in buttons_of(q) if d.startswith("Q:a:")]
    check(len(answers) >= 2, "السؤال يعرض الخيارات")
    before = await users.points_of(STUDENT)
    qid = int(answers[0].split(":")[2])
    item = await content.quiz_get(qid)
    right = next(d for d in answers if int(d.split(":")[3]) == item["answer"])
    await click(app, STUDENT, right)
    after = await users.points_of(STUDENT)
    check(after == before + item["points"], "الإجابة الصحيحة تضيف النقاط")
    await click(app, STUDENT, right)
    check(await users.points_of(STUDENT) == after, "لا يمكن احتساب نفس الإجابة مرتين")

    print("\n🛠️ المشرف: رفع دروس")
    fake.reset()
    await send(app, OWNER, "/admin")
    check("لوحة المشرفين" in fake.sent_to(OWNER)[-1]["text"], "اللوحة تفتح للمالك")
    await send(app, STUDENT, "/admin")
    check(not any("لوحة المشرفين" in (p.get("text") or "") for p in fake.sent_to(STUDENT)), "اللوحة لا تفتح للطالب")
    await click(app, STUDENT, "A:n:root")
    check(not any("إدارة الدروس" in (p.get("text") or "") for p in fake.sent_to(STUDENT)), "أزرار الإدارة مرفوضة للطالب")

    subj = next(n for n in catalog.doc()["nodes"].values() if n["name"] == "علوم القرآن")
    await click(app, OWNER, f"A:upl:{subj['id']}")
    await send(app, OWNER, None, document={"file_id": "NEW1", "file_unique_id": "n1", "file_name": "محاضرة_1_المكي_والمدني.pdf"})
    await send(app, OWNER, None, document={"file_id": "NEW2", "file_unique_id": "n2", "file_name": "x.pdf"},
               caption="أسباب النزول")
    await send(app, OWNER, "فيديو الشرح | https://youtube.com/watch?v=1")
    items = catalog.lessons_of(subj["id"])
    check([l["title"] for l in items] == ["محاضرة 1 المكي والمدني", "أسباب النزول", "فيديو الشرح"],
          f"الرفع الجماعي مع العناوين التلقائية ({[l['title'] for l in items]})")
    check(all(catalog.is_new(l) for l in items), "الدروس الجديدة موسومة 🆕")
    fake.reset()
    await click(app, OWNER, "A:ud")
    await click(app, OWNER, "A:nt:y")
    await asyncio.sleep(0.5)
    notified = [p for a, p in fake.calls if a == "sendMessage" and "دروس جديدة" in (p.get("text") or "")]
    check(len(notified) >= 2, f"إشعار الدروس الجديدة أُرسل ({len(notified)})")

    print("\n🗑️ الحذف والاسترجاع")
    first = items[0]["id"]
    await click(app, OWNER, f"A:lxok:{first}")
    check(catalog.lesson(first) is None, "الحذف يعمل")
    await click(app, OWNER, "A:trr:0")
    check(catalog.lesson(first) is not None, "الاسترجاع من السلة يعمل")
    sem_node = catalog.node(subj["parent"])
    n_before = catalog.count_lessons()
    await click(app, OWNER, f"A:delok:{sem_node['id']}")
    check(catalog.node(sem_node["id"]) is None, "حذف مسار كامل يعمل")
    await click(app, OWNER, "A:trr:0")
    check(catalog.count_lessons() == n_before, "استرجاع المسار الكامل بدروسه")

    print("\n🚚 نقل درس")
    target = next(n for n in catalog.doc()["nodes"].values() if n["name"] == "عقيدة 3")
    await click(app, OWNER, f"A:lm:{first}")
    await click(app, OWNER, f"A:mvh:{target['id']}")
    check(catalog.lesson(first)["subj"] == target["id"], "النقل بين المواد يعمل")

    print("\n➕ إضافة أقسام دفعة واحدة")
    await click(app, OWNER, "A:add:root")
    await send(app, OWNER, "📙 سنة ثالثة\n📕 ماستر")
    names = [n["name"] for n in catalog.children("root")]
    check("📙 سنة ثالثة" in names and "📕 ماستر" in names, "أضيفت سنتان دفعة واحدة")

    print("\n📝 إضافة سؤال كويز بالخطوات")
    await click(app, OWNER, "A:qa")
    await send(app, OWNER, "ما أول ما نزل؟")
    await send(app, OWNER, "اقرأ\nالمدثر\nالفاتحة")
    await click(app, OWNER, "A:qc:0")
    await click(app, OWNER, "A:qp:3")
    await send(app, OWNER, "حديث عائشة في البخاري")
    fiqh = next(n for n in catalog.doc()["nodes"].values() if n["name"] == "فقه العبادات 1")
    await click(app, OWNER, f"A:qpk:{catalog.path_nodes(fiqh['id'])[0]['id']}")
    await click(app, OWNER, f"A:qss:{fiqh['id']}")
    qs = await content.quiz_items()
    check(qs[-1]["q"] == "ما أول ما نزل؟" and qs[-1]["points"] == 3 and qs[-1]["explain"]
          and qs[-1].get("subj") == fiqh["id"], "السؤال حُفظ كاملاً ومربوطاً بالمادة")

    print("\n📥 إضافة أسئلة جماعية")
    n0 = len(await content.quiz_items())
    await click(app, OWNER, "A:qb")
    await click(app, OWNER, f"A:qss:{fiqh['id']}")
    fake.reset()
    await send(app, OWNER, "ما فرائض الوضوء عند المالكية؟\n- أربع\n+ سبع\n- عشر\n? النية والدلك والفور...\n\n"
                           "حكم النية في الوضوء\n+ فرض\n- سنة\n* 3\n\nسؤال بلا إجابة صحيحة\n- أ\n- ب")
    qs = await content.quiz_items()
    check(len(qs) == n0 + 2 and qs[-1]["points"] == 3 and all(q.get("subj") == fiqh["id"] for q in qs[-2:]),
          "أُضيف سؤالان مربوطان بالمادة")
    check("لم يُضف" in fake.sent_to(OWNER)[-1]["text"], "السؤال الناقص رُفض مع بيان السبب")
    await send(app, OWNER, "سؤال رابع\n+ نعم\n- لا")
    check(len(await content.quiz_items()) == n0 + 3, "يبقى جاهزاً لدفعة أخرى")
    await click(app, OWNER, "A:q:0")

    print("\n🎯 الكويز حسب المادة والمراجعة الذكية")
    fake.reset()
    await click(app, STUDENT, "Q:menu")
    check("اختبار في مادة" in json.dumps(fake.sent_to(STUDENT)[-1]["reply_markup"], ensure_ascii=False), "قائمة الاختبارات")
    await click(app, STUDENT, "Q:subj:0")
    check(f"Q:go:s{fiqh['id']}" in json.dumps(fake.sent_to(STUDENT)[-1]["reply_markup"]), "المادة تظهر في القائمة")
    await click(app, STUDENT, f"Q:go:s{fiqh['id']}")
    qmsg = fake.sent_to(STUDENT)[-1]
    ans = [d for d in buttons_of(qmsg) if d.startswith("Q:a:")]
    qid = int(ans[0].split(":")[2])
    item = await content.quiz_get(qid)
    check(item.get("subj") == fiqh["id"], "السؤال من المادة المختارة")
    wrong = next(d for d in ans if int(d.split(":")[3]) != item["answer"])
    wk0 = await users.weekly_points(STUDENT)
    await click(app, STUDENT, wrong)
    due, total = await users.review_counts(STUDENT)
    check(total >= 1 and due == 0, "الخطأ دخل المراجعة (يستحق غداً لا الآن)")
    await store.raw("ZADD", users.K_REVIEW(STUDENT), 0, qid)  # نجعله مستحقاً الآن
    await send(app, STUDENT, "/start")
    check("للمراجعة" in fake.sent_to(STUDENT)[-1]["text"], "الرئيسية تنبّه للمراجعة المستحقة")
    await click(app, STUDENT, "Q:go:r")
    rmsg = fake.sent_to(STUDENT)[-1]
    rans = [d for d in buttons_of(rmsg) if d.startswith("Q:a:")]
    check(rans and int(rans[0].split(":")[2]) == qid, "المراجعة تعرض السؤال الذي أخطأ فيه")
    right = next(d for d in rans if int(d.split(":")[3]) == item["answer"])
    await click(app, STUDENT, right)
    check(await store.hget(users.K_RBOX(STUDENT), qid) == "1", "الإجابة الصحيحة رقّته للصندوق التالي (3 أيام)")
    check(await users.weekly_points(STUDENT) == wk0 + 1, "المراجعة تعطي نقطة واحدة وتُحسب أسبوعياً")
    for _ in range(3):
        await users.review_right(STUDENT, qid)
    check(await store.hget(users.K_RBOX(STUDENT), qid) is None, "بعد 4 مراجعات صحيحة يخرج من المراجعة")
    await click(app, STUDENT, "Q:go:r")
    check("لا أسئلة مستحقة" in fake.sent_to(STUDENT)[-1]["text"], "رسالة إتمام المراجعة")

    print("\n🔥 السلسلة")
    from datetime import timedelta as _td
    y = (datetime.now(config.TZ).date() - _td(days=1)).isoformat()
    await users.set_profile(STUDENT2, streak=4, streak_day=y, streak_best=4)
    r = await users.record_answer(STUDENT2, False, 0)
    check(r["streak"] == 5 and r["streak_up"], "إجابة اليوم بعد أمس ترفع السلسلة إلى 5")
    r = await users.record_answer(STUDENT2, True, 2)
    check(r["streak"] == 5 and not r["streak_up"], "إجابة ثانية في نفس اليوم لا تضاعفها")
    old = (datetime.now(config.TZ).date() - _td(days=3)).isoformat()
    await users.set_profile(STUDENT2, streak_day=old)
    check(users.current_streak(await users.profile(STUDENT2)) == 0, "تنقطع السلسلة بعد غياب يومين")

    print("\n📅 جدول المحاضرات")
    from app.content import DAYS, today_index
    spec_id = (await users.profile(STUDENT))["spec"]
    await click(app, OWNER, "A:tt")
    await click(app, OWNER, f"A:tte:{spec_id}")
    tday = DAYS[today_index()]
    fake.reset()
    await send(app, OWNER, f"{tday} | 08:00-09:30 | فقه العبادات | المدرج 2 | أ. بن علي\n"
                           f"{tday} | 10h-11h30 | أصول الفقه\nسطر غير مفهوم")
    tt = (await content.timetable_all()).get(spec_id, [])
    check(len(tt) == 2, "حُفظت حصتان")
    check("لم تُفهم" in fake.sent_to(OWNER)[-1]["text"], "السطر الخاطئ أُبلغ عنه")
    await click(app, STUDENT, "TT:t")
    t = fake.sent_to(STUDENT)[-1]["text"]
    check("فقه العبادات" in t and "المدرج 2" in t, "الطالب يرى محاضرات اليوم")
    await click(app, STUDENT, "TT:w")
    check(tday in fake.sent_to(STUDENT)[-1]["text"], "عرض الأسبوع")
    await click(app, NEWBIE, "TT:t")
    check("فقه العبادات" in fake.sent_to(NEWBIE)[-1]["text"], "طالب نفس التخصص يرى الجدول")
    await click(app, OWNER, f"A:tte:{spec_id}")
    check("الجدول الحالي" in fake.sent_to(OWNER)[-1]["text"], "المشرف يرى الجدول الحالي لتعديله")

    print("\n🗓️ الامتحانات")
    d7 = (datetime.now(config.TZ).date() + timedelta(days=7)).isoformat()
    await click(app, OWNER, "A:ce")
    await send(app, OWNER, f"أصول الفقه 3 | {d7}\nسطر خاطئ")
    await click(app, OWNER, f"A:cey:{year1['id']}")
    ex = await content.upcoming_exams()
    check(len(ex) == 1 and ex[0]["days"] == 7, "أضيف الامتحان")
    fake.reset()
    await send(app, NEWBIE, "/start")
    check("أقرب امتحان" in fake.sent_to(NEWBIE)[-1]["text"], "العدّ التنازلي في الرئيسية")

    print("\n📢 الإعلان والاستطلاع")
    fake.reset()
    await click(app, OWNER, "A:b")
    await send(app, OWNER, "إعلان: غداً عطلة")
    await click(app, OWNER, "A:bt:all")
    await click(app, OWNER, "A:bgo")
    await asyncio.sleep(0.5)
    copies = [p for a, p in fake.calls if a == "copyMessage"]
    check(len(copies) >= 3, f"الإعلان نُسخ للطلاب ({len(copies)})")
    await click(app, OWNER, "A:pn")
    await send(app, OWNER, "أي موعد؟\nالسبت\nالأحد")
    await asyncio.sleep(0.5)
    p = await content.poll_doc.get()
    await click(app, STUDENT, f"POLL:{p['id']}:1")
    await click(app, STUDENT2, f"POLL:{p['id']}:1")
    counts, total = await content.poll_counts()
    check(counts == [0, 2] and total == 2, "التصويت يعمل")

    print("\n⏰ المهام المجدولة")
    from app import jobs
    from types import SimpleNamespace
    ctx = SimpleNamespace(bot=app.bot)
    fake.reset()
    await users.toggle_mute(STUDENT2, "morning")
    await jobs.job_morning(ctx)
    got = {str(p["chat_id"]) for a, p in fake.calls if a == "sendMessage" and "أذكار الصباح" in (p.get("text") or "")}
    check(str(STUDENT) in got and str(STUDENT2) not in got, "الطالب الذي أوقف الأذكار لا تصله")
    fake.reset()
    await jobs.job_morning(ctx)
    check(not fake.calls, "لا تُرسل نفس الرسالة اليومية مرتين")
    await jobs.job_wird(ctx)
    check(any("سورة الكهف" in (p.get("text") or "") for a, p in fake.calls), "ورد اليوم من التقويم")
    fake.reset()
    await jobs.job_exams(ctx)
    check(any("تذكير بامتحان" in (p.get("text") or "") for a, p in fake.calls), "تذكير الامتحان قبل أسبوع")
    fake.reset()
    await jobs.job_timetable(ctx)
    got = {str(p["chat_id"]) for a, p in fake.calls if a == "sendMessage" and "محاضرات اليوم" in (p.get("text") or "")}
    check(str(STUDENT) in got and str(NEWBIE) in got and str(STUDENT2) not in got,
          "تذكير المحاضرات يصل لطلاب التخصص فقط")
    fake.reset()
    await store.raw("ZADD", users.K_REVIEW(STUDENT2), 0, 1)
    await jobs.job_review(ctx)
    got = {str(p["chat_id"]) for a, p in fake.calls if a == "sendMessage"}
    check(got == {str(STUDENT2)}, "تذكير المراجعة لمن لديه أسئلة مستحقة فقط")
    fake.reset()
    await jobs.job_weekly(ctx)
    check(any("نتائج تحدي الأسبوع" in (p.get("text") or "") for a, p in fake.calls), "إعلان نتائج الأسبوع")
    fake.reset()
    await jobs.job_backup(ctx)
    check(any(a == "sendDocument" and str(p["chat_id"]) == str(ADMIN_CHAT) for a, p in fake.calls), "النسخة الأسبوعية أُرسلت")

    print("\n💾 النسخ الاحتياطي والاسترجاع")
    from app import backup
    d = await backup.dump()
    n_les = catalog.count_lessons()
    await catalog.delete_node(catalog.children("root")[0]["id"])
    check(catalog.count_lessons() < n_les, "حُذف جزء من البيانات")
    await backup.restore(d)
    check(catalog.count_lessons() == n_les, "الاسترجاع أعاد كل الدروس")
    check(await users.points_of(STUDENT) > 0, "الاسترجاع أعاد النقاط")

    print("\n🕷️ زحف على أزرار المشرف")
    fake.reset()
    clicks, _ = await crawl(app, fake, OWNER, ["A:home"],
                            skip=("A:x", "A:delok", "A:lxok", "A:rsok", "A:bgo", "A:qxok", "A:adx",
                                  "A:cd", "A:tx", "A:cx", "A:lxq", "A:trr", "A:nt", "A:ud"))
    check(clicks > 40, f"ضُغط {clicks} زراً في اللوحة")
    probs = validate_calls(fake)
    check(not probs, "HTML وأزرار اللوحة سليمة" + (f" — {probs[:3]}" if probs else ""))

    print("\n🔒 الأمان")
    import render_webhook
    from starlette.testclient import TestClient
    tc = TestClient(render_webhook.web_app)
    r = tc.post("/telegram", json={"update_id": 1})
    check(r.status_code == 403, "الـ Webhook يرفض الطلب بلا كلمة سر")
    r = tc.post("/telegram", json={"update_id": 1}, headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"})
    check(r.status_code == 403, "ويرفض كلمة السر الخاطئة")
    check(tc.get("/health").status_code == 200, "/health يعمل")

    await app.stop()
    await app.shutdown()
    print("\n" + ("✅ كل الاختبارات نجحت" if not failures else f"❌ فشل {len(failures)}:\n- " + "\n- ".join(failures)))
    return 0 if not failures else 1


async def migrate_again_is_noop():
    from app import migrate
    return (await migrate.run()) is None


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

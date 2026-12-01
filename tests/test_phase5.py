"""اختبار مزايا المرحلة الخامسة.

التشغيل:  python -m tests.test_phase5
"""

import os
import sys
import json
import time
import asyncio
from datetime import datetime

os.environ["BOT_TOKEN"] = "123456:TEST"
os.environ.pop("UPSTASH_REDIS_REST_URL", None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from telegram import Update  # noqa: E402

from tests.fake_telegram import FakeTelegram  # noqa: E402
from tests.test_e2e import (send, click, check, failures, seed_old, buttons_of, validate_calls,  # noqa: E402
                            errors_reported, user, chat, ids, STUDENT, STUDENT2, NEWBIE, OWNER, ADMIN_CHAT)
from app import config, users, content  # noqa: E402
from app.content_data import AZKAR_FULL  # noqa: E402
from app.storage import store  # noqa: E402
from app.handlers import post_init, religious  # noqa: E402
from app import jobs  # noqa: E402
import bot as bot_module  # noqa: E402

TIMES = {"timings": {"Fajr": "06:01", "Sunrise": "07:30", "Dhuhr": "12:40", "Asr": "15:20",
                     "Maghrib": "17:45", "Isha": "19:10"},
         "date": {"hijri": {"day": "10", "month": {"ar": "جمادى الآخرة"}, "year": "1448"}}}
CONTENT_ADMIN = 777


async def click_group(app, uid, data, mid):
    u = Update.de_json({"update_id": next(ids), "callback_query": {
        "id": str(next(ids)), "from": user(uid), "chat_instance": "g", "data": data,
        "message": {"message_id": mid, "date": int(time.time()), "chat": chat(ADMIN_CHAT), "text": "x",
                    "from": user(999000)}}}, app.bot)
    await app.process_update(u)


def texts_to(fake, cid):
    return [p.get("text") or "" for p in fake.sent_to(cid)]


async def main():
    async def fake_fetch(idx):
        return TIMES
    religious.fetch_times = fake_fetch

    fake = FakeTelegram()
    app = bot_module.build_app(request=fake, get_updates_request=fake, updater=None)
    await seed_old()
    await app.initialize()
    await post_init(app)
    await app.start()
    from types import SimpleNamespace
    ctx = SimpleNamespace(bot=app.bot)

    # ────────────────────────────────────────────
    print("\n📿 الأذكار كاملة بالعدّاد")
    fake.reset()
    await click(app, STUDENT, "AZ:menu")
    check("AZR:m:0:0" in buttons_of(fake.sent_to(STUDENT)[-1]), "قائمة الأذكار")
    items = AZKAR_FULL["m"]
    await click(app, STUDENT, "AZR:m:0:0")
    first = fake.sent_to(STUDENT)[-1]
    check("الْحَيُّ الْقَيُّومُ" in first["text"] and "1/15" in first["text"], "أول ذكر: آية الكرسي")
    # المعوذة الأولى ×3: الضغط 3 مرات ينقل للذكر التالي
    await click(app, STUDENT, "AZR:m:1:1")
    check("(1/3)" in json.dumps(fake.sent_to(STUDENT)[-1]["reply_markup"], ensure_ascii=False), "العدّاد 1/3")
    await click(app, STUDENT, "AZR:m:1:3")
    check("3/15" in fake.sent_to(STUDENT)[-1]["text"], "بعد اكتمال العدد ينتقل للذكر التالي تلقائياً")
    await click(app, STUDENT, f"AZR:m:{len(items) - 1}:{items[-1]['n']}")
    check("أتممت أذكار الصباح" in fake.sent_to(STUDENT)[-1]["text"], "رسالة الإتمام")
    check((await users.profile(STUDENT)).get("azkar_m") == users.today(), "سُجّل الإتمام لليوم")
    await click(app, STUDENT, "AZ:menu")
    check("أذكار الصباح ✅" in json.dumps(fake.sent_to(STUDENT)[-1]["reply_markup"], ensure_ascii=False),
          "علامة ✅ في القائمة")
    await click(app, STUDENT, "AZR:e:0:0")
    check("أمسينا" in json.dumps([AZKAR_FULL["e"][4]["t"]], ensure_ascii=False) and
          "أعوذ بكلمات الله التامات" in json.dumps(AZKAR_FULL["e"], ensure_ascii=False), "نصوص المساء خاصة بالمساء")

    # ────────────────────────────────────────────
    print("\n📖 وردي من القرآن")
    fake.reset()
    await click(app, STUDENT2, "QR:show")
    check("QR:goal" in buttons_of(fake.sent_to(STUDENT2)[-1]), "يطلب تحديد الهدف أولاً")
    await click(app, STUDENT2, "QR:g:4")
    await send(app, STUDENT2, "/start")
    check(any("وردك اليوم" in t for t in texts_to(fake, STUDENT2)), "الرئيسية تذكّر بالورد")
    await click(app, STUDENT2, "QR:log:4")
    st = users.quran_status(await users.profile(STUDENT2))
    check(st["page"] == 4 and st["streak"] == 1 and st["done_today"], "سُجّلت 4 صفحات والسلسلة 1")
    await click(app, STUDENT2, "QR:log:4")
    st = users.quran_status(await users.profile(STUDENT2))
    check(st["streak"] == 1 and st["today"] == 8, "تسجيل ثانٍ في نفس اليوم لا يضاعف السلسلة")
    await click(app, STUDENT2, "QR:pos")
    await send(app, STUDENT2, "600")
    await click(app, STUDENT2, "QR:other")
    await send(app, STUDENT2, "10")
    st = users.quran_status(await users.profile(STUDENT2))
    check(st["khatma"] == 1 and st["page"] == 6, f"الختمة اكتملت وبدأت الثانية (ص {st['page']})")
    check(any("ختمت القرآن" in t for t in texts_to(fake, STUDENT2)), "تهنئة بالختمة")
    await click(app, STUDENT2, "QR:other")
    await send(app, STUDENT2, "abc")
    check("رقماً" in texts_to(fake, STUDENT2)[-1], "رفض الإدخال غير الرقمي")
    await click(app, STUDENT2, "home")
    await users.set_profile(STUDENT, qr_goal=2)
    fake.reset()
    await jobs.job_quran(ctx)
    got = {str(p["chat_id"]) for a, p in fake.calls if a == "sendMessage"}
    check(str(STUDENT) in got and str(STUDENT2) not in got, "التذكير المسائي لمن لم يقرأ فقط")

    # ────────────────────────────────────────────
    print("\n🕌 تنبيه الأذان")
    fake.reset()
    await users.set_profile(NEWBIE, wilaya=33)
    await click(app, NEWBIE, "PR:show")
    check("PR:al" in buttons_of(fake.sent_to(NEWBIE)[-1]), "زر التنبيه في شاشة المواقيت")
    await click(app, NEWBIE, "PR:al")
    check("PR:as:10" in buttons_of(fake.sent_to(NEWBIE)[-1]), "خيارات التنبيه")
    await click(app, NEWBIE, "PR:as:10")
    check(NEWBIE in await users.adhan_subs(), "اشتُرك")
    check("قبله بـ 10" in json.dumps(fake.sent_to(NEWBIE)[-1]["reply_markup"], ensure_ascii=False), "الحالة تظهر")
    now = datetime.now(config.TZ).replace(hour=12, minute=30, second=5)
    due = await religious.adhan_due(now)
    check(any(u == NEWBIE and k == "Dhuhr" for u, k, *_ in due), "تنبيه الظهر 12:30 (قبل 12:40 بعشر دقائق)")
    check("بعد <b>10 دقائق</b>" in religious.adhan_text("Dhuhr", "12:40", 33, 10), "نص التنبيه")
    check(not await religious.adhan_due(now.replace(minute=31)), "لا تنبيه في دقيقة أخرى")
    orig = religious.adhan_due

    async def due_now(n=None):
        return [(NEWBIE, "Asr", "15:20", 33, 0)]
    religious.adhan_due = due_now
    fake.reset()
    await jobs.job_minute(ctx)
    await jobs.job_minute(ctx)
    sent = [p for a, p in fake.calls if a == "sendMessage" and "صلاة العصر" in (p.get("text") or "")]
    check(len(sent) == 1, "يُرسل مرة واحدة في الدقيقة حتى لو تكرر الفحص")
    religious.adhan_due = orig
    await click(app, NEWBIE, "PR:as:off")
    check(NEWBIE not in await users.adhan_subs(), "إلغاء الاشتراك")
    due = await religious.adhan_due(now)
    check(not any(u == NEWBIE for u, *_ in due), "أُعيد بناء الجدول بعد الإلغاء")

    # ────────────────────────────────────────────
    print("\n❓ الأسئلة الشائعة")
    fake.reset()
    await click(app, OWNER, "A:fqa")
    await send(app, OWNER, "متى تبدأ امتحانات السداسي الأول؟\nتبدأ يوم 12 جانفي.\n\n"
                           "كيف أحصل على شهادة مدرسية؟\nمن مصلحة التمدرس.\nأحضر بطاقة الطالب.")
    faq = await content.faq()
    check(len(faq) == 2 and "بطاقة الطالب" in faq[1]["a"], "أُضيف سؤالان (الجواب متعدد الأسطر)")
    fake.reset()
    await click(app, STUDENT, "H")
    check("FAQ:0" in buttons_of(fake.sent_to(STUDENT)[-1]), "زر الأسئلة الشائعة في المساعدة")
    await send(app, STUDENT, "موعد امتحان السداسي الاول؟")
    await click(app, STUDENT, "FT:m")
    sug = fake.sent_to(STUDENT)[-1]
    check("قد تجد جوابك" in sug["text"] and "FAQ:v:0" in buttons_of(sug), "اقتراح السؤال الشائع قبل الإرسال")
    check(not any("رسالة جديدة" in t for t in texts_to(fake, ADMIN_CHAT)), "لم تُرسل للمشرفين بعد")
    await click(app, STUDENT, "FAQ:v:0")
    ans = fake.sent_to(STUDENT)[-1]
    check("12 جانفي" in ans["text"] and "FT:mf" in buttons_of(ans), "الجواب مع خيار «لم يُجب سؤالي»")
    await click(app, STUDENT, "FT:mf")
    check(any("رسالة جديدة" in t for t in texts_to(fake, ADMIN_CHAT)), "أُرسلت عند الإصرار")
    fake.reset()
    await click(app, STUDENT2, "MSG:ask")
    await send(app, STUDENT2, "اريد شهادة مدرسية من فضلكم")
    check("قد تجد جوابك" in texts_to(fake, STUDENT2)[-1], "الاقتراح يعمل في «راسل المشرفين» أيضاً")
    fake.reset()
    await click(app, STUDENT2, "MSG:ask")
    await send(app, STUDENT2, "السلام عليكم، الملف رقم 3 لا يفتح")
    check(any("رسالة جديدة" in t for t in texts_to(fake, ADMIN_CHAT)), "رسالة بلا تطابق تُرسل مباشرة")

    # ────────────────────────────────────────────
    print("\n💬 الردود الجاهزة وحالة الرسائل")
    await click(app, OWNER, "A:cra")
    await send(app, OWNER, "سنضيف الدرس قريباً بإذن الله.\n\nراجع أستاذ المادة.")
    check(len(await content.canned()) == 2, "أُضيف ردّان")
    fake.reset()
    await click(app, STUDENT, "MSG:ask")
    await send(app, STUDENT, "أين درس الزكاة؟")
    hdr = next(p for a, p in fake.calls if a == "sendMessage" and "رسالة جديدة" in (p.get("text") or ""))
    h = hdr["_mid"]
    edit = next(p for a, p in fake.calls if a == "editMessageReplyMarkup" and int(p["message_id"]) == h)
    check(f"CR:{h}:0" in buttons_of(edit) and f"CR:{h}:done" in buttons_of(edit), "أزرار الردود تحت رأس الرسالة")
    tks = await content.tickets_open()
    check(any(x == h for x, _ in tks), "الرسالة مفتوحة")
    fake.reset()
    await click_group(app, STUDENT, f"CR:{h}:0", h)
    check(not any("سنضيف الدرس" in t for t in texts_to(fake, STUDENT)), "طالب لا يستطيع استعمال الردود الجاهزة")
    await click_group(app, OWNER, f"CR:{h}:0", h)
    check(any("سنضيف الدرس قريباً" in t for t in texts_to(fake, STUDENT)), "الرد الجاهز وصل للطالب")
    check(not any(x == h for x, _ in await content.tickets_open()), "أُغلقت الرسالة")
    ed = [p for a, p in fake.calls if a == "editMessageText" and int(p.get("message_id", 0)) == h]
    check(ed and "رُدّ عليها" in ed[-1]["text"] and not ed[-1].get("reply_markup"), "رأس الرسالة يُظهر «رُدّ عليها» بلا أزرار")
    # الإغلاق بالرد العادي (Reply)
    fake.reset()
    await click(app, STUDENT2, "MSG:ask")
    await send(app, STUDENT2, "سؤال آخر عن الجدول")
    h2 = next(p for a, p in fake.calls if a == "sendMessage" and "رسالة جديدة" in (p.get("text") or ""))["_mid"]
    await send(app, OWNER, "الجدول منشور في القسم.", cid=ADMIN_CHAT,
               reply_to_message={"message_id": h2, "date": int(time.time()), "chat": chat(ADMIN_CHAT)})
    check(not any(x == h2 for x, _ in await content.tickets_open()), "الرد بـ Reply يغلق الرسالة أيضاً")
    # لوحة الرسائل المفتوحة
    fake.reset()
    await click(app, STUDENT, "MSG:ask")
    await send(app, STUDENT, "رسالة ثالثة")
    await send(app, OWNER, "/admin")
    check("المفتوحة (" in json.dumps(fake.sent_to(OWNER)[-1]["reply_markup"], ensure_ascii=False), "عدد المفتوحة في اللوحة")
    await click(app, OWNER, "A:tk")
    tk_btns = buttons_of(fake.sent_to(OWNER)[-1])
    close = next(d for d in tk_btns if d.startswith("A:tkc:"))
    await click(app, OWNER, close)
    check(not any(f"A:tkc:{x}" == close for x, _ in await content.tickets_open()), "الإغلاق من اللوحة")

    # ────────────────────────────────────────────
    print("\n👥 الأدوار")
    fake.reset()
    await click(app, OWNER, "A:ada")
    await send(app, OWNER, str(CONTENT_ADMIN))
    await click(app, OWNER, f"A:adr:{CONTENT_ADMIN}:content")
    check((await users.roles()).get(CONTENT_ADMIN) == "content", "عُيّن مشرف محتوى")
    fake.reset()
    await send(app, CONTENT_ADMIN, "/admin")
    menu = json.dumps(fake.sent_to(CONTENT_ADMIN)[-1]["reply_markup"], ensure_ascii=False)
    check("A:n:root" in menu and "A:b\"" not in menu and "A:tk" not in menu, "قائمته: المحتوى فقط")
    await click(app, CONTENT_ADMIN, "A:b")
    check(not any("إعلان جديد" in t for t in texts_to(fake, CONTENT_ADMIN)), "لا يصل إلى الإعلانات")
    await click(app, CONTENT_ADMIN, "A:ad")
    check(not any("المشرفون والأدوار" in t for t in texts_to(fake, CONTENT_ADMIN)), "ولا إلى إدارة المشرفين")
    await click(app, CONTENT_ADMIN, "A:n:root")
    check(any("إدارة الدروس" in t for t in texts_to(fake, CONTENT_ADMIN)), "يصل إلى الدروس")
    await click(app, CONTENT_ADMIN, "A:q:0")
    check(any("بنك الأسئلة" in t for t in texts_to(fake, CONTENT_ADMIN)), "ويصل إلى الكويز")
    await click(app, OWNER, f"A:adr:{CONTENT_ADMIN}:admin")
    fake.reset()
    await click(app, CONTENT_ADMIN, "A:b")
    check(any("إعلان جديد" in t for t in texts_to(fake, CONTENT_ADMIN)), "بعد الترقية يصل إلى الإعلانات")
    fake.reset()
    await click(app, CONTENT_ADMIN, f"A:adr:{OWNER}:content")
    check((await users.roles()).get(OWNER) is None, "المشرف العام لا يغيّر الأدوار (للمالك فقط)")

    # ────────────────────────────────────────────
    print("\n⏰ جدولة الإعلان")
    fake.reset()
    await click(app, OWNER, "A:b")
    await send(app, OWNER, "تذكير: غداً آخر أجل لإيداع البحوث")
    await click(app, OWNER, "A:bt:all")
    await click(app, OWNER, "A:bsch")
    await send(app, OWNER, "08:00 xx")
    check("لم أفهم" in texts_to(fake, OWNER)[-1], "وقت غير مفهوم يُرفض")
    await send(app, OWNER, "غدا 07:00")
    await click(app, OWNER, "A:bsok")
    sl = await content.sched_list()
    check(len(sl) == 1, "جُدول")
    await click(app, OWNER, "A:bl")
    await click(app, OWNER, "A:bsx:0")
    check(len(await content.sched_list()) == 0, "الإلغاء")
    await click(app, OWNER, "A:b")
    await send(app, OWNER, "إعلان مجدول")
    await click(app, OWNER, "A:bt:all")
    await click(app, OWNER, "A:bsch")
    await send(app, OWNER, "23:59" if datetime.now(config.TZ).strftime("%H:%M") < "23:58" else "غدا 00:30")
    await click(app, OWNER, "A:bsok")
    ts, it, raw = (await content.sched_list())[0]
    await store.raw("ZADD", content.K_SCHED(), int(time.time()) - 5, raw)  # نجعله مستحقاً الآن
    content._sched_invalidate()
    fake.reset()
    await jobs.job_minute(ctx)
    copies = [p for a, p in fake.calls if a == "copyMessage"]
    check(len(copies) >= 3, f"أُرسل للطلاب عند حلول الموعد ({len(copies)})")
    check(any("إعلانك المجدول" in t for t in texts_to(fake, OWNER)), "إشعار المرسِل")
    fake.reset()
    await jobs.job_minute(ctx)
    check(not any(a == "copyMessage" for a, _ in fake.calls), "لا يُرسل مرتين")

    errs = errors_reported(fake)
    probs = validate_calls(fake)
    check(not errs, "لا أخطاء غير معالجة" + (f": {errs[0][:300]}" if errs else ""))
    check(not probs, "HTML سليم" + (f": {probs[:2]}" if probs else ""))

    await app.stop()
    await app.shutdown()
    print("\n" + ("✅ كل اختبارات المرحلة الخامسة نجحت" if not failures else
                  f"❌ فشل {len(failures)}:\n- " + "\n- ".join(failures)))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

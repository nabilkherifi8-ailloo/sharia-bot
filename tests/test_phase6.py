"""اختبار حفظ المتون وحاسبة المواريث وإزالة المزايا القديمة.

التشغيل:  python -m tests.test_phase6
"""

import os
import sys
import json
import asyncio

os.environ["BOT_TOKEN"] = "123456:TEST"
os.environ.pop("UPSTASH_REDIS_REST_URL", None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.fake_telegram import FakeTelegram  # noqa: E402
from tests.test_e2e import (send, click, check, failures, seed_old, buttons_of, validate_calls,  # noqa: E402
                            errors_reported, STUDENT, OWNER)
from app import mutoon  # noqa: E402
from app.handlers import post_init  # noqa: E402
import bot as bot_module  # noqa: E402


def last(fake, uid):
    return fake.sent_to(uid)[-1]


async def main():
    fake = FakeTelegram()
    app = bot_module.build_app(request=fake, get_updates_request=fake, updater=None)
    await seed_old()
    await app.initialize()
    await post_init(app)
    await app.start()

    print("\n🏠 الرئيسية بعد التعديل")
    fake.reset()
    await send(app, STUDENT, "/start")
    home = json.dumps(last(fake, STUDENT)["reply_markup"], ensure_ascii=False)
    check("MT:0" in home and "MW:start" in home, "زرّا حفظ المتون وحاسبة المواريث موجودان")
    hb = set(buttons_of(last(fake, STUDENT)))
    check(not hb & {"Q:menu", "FAV:0", "REC:0", "T:0", "P:board:w"},
          "أُزيلت: الاختبارات، المفضلة، آخر ما فتحت، القاموس، الترتيب")
    for old in ("Q:menu", "FAV:0", "REC:0", "T:0", "P:board:w"):
        before = len(fake.calls)
        await click(app, STUDENT, old)
        check(not errors_reported(fake, before), f"الزر القديم {old} لا يسبب خطأ")

    print("\n🧾 حفظ المتون")
    fake.reset()
    await click(app, STUDENT, "MT:0")
    lst = last(fake, STUDENT)
    ids = [d for d in buttons_of(lst) if d.startswith("MT:o:")]
    check(set(ids) == {"MT:o:bq", "MT:o:hy", "MT:o:rh", "MT:o:aj"}, "المتون الأربعة في القائمة")
    check("0/34" in json.dumps(lst["reply_markup"], ensure_ascii=False), "البيقونية 34 بيتاً")
    await click(app, STUDENT, "MT:o:bq")
    check("المصدر" in last(fake, STUDENT)["text"], "صفحة المتن تذكر المصدر")
    await click(app, STUDENT, "MT:l:bq:0")
    t = last(fake, STUDENT)["text"]
    check("أَبْدَأُ بِالحَمْدِ" in t and "1–5 من 34" in t, "المقطع الأول: الأبيات 1–5")
    await click(app, STUDENT, "MT:q:bq:0:0:0")
    t = last(fake, STUDENT)["text"]
    check("أَبْدَأُ بِالحَمْدِ …" in t and "مُحَمَّدٍ خَيْرِ" not in t, "التسميع يعرض التلميح فقط")
    await click(app, STUDENT, "MT:q:bq:0:0:1")
    check("مُحَمَّدٍ خَيْرِ" in last(fake, STUDENT)["text"], "«أظهر» يكشف البيت")
    for j in range(5):
        await click(app, STUDENT, f"MT:g:bq:0:{j}:{0 if j == 3 else 1}")
    t = last(fake, STUDENT)["text"]
    check("4" in t and "أعد المقطع" in json.dumps(last(fake, STUDENT)["reply_markup"], ensure_ascii=False),
          "ملخص المقطع: أتقن 4 من 5")
    p = await mutoon.progress(STUDENT, "bq")
    check(p["m"] == [0, 1, 2, 4] and p["r"] == [3], "التقدّم: المتقن والمراجعة محفوظان")
    await click(app, STUDENT, "MT:g:bq:0:3:1")
    p = await mutoon.progress(STUDENT, "bq")
    check(3 in p["m"] and not p["r"], "إعادة البيت الرابع بنجاح تنقله للمتقن")
    await click(app, STUDENT, "MT:l:bq:0")
    for j in range(5):
        await click(app, STUDENT, f"MT:g:bq:0:{j}:1")
    check("المقطع التالي" in json.dumps(last(fake, STUDENT)["reply_markup"], ensure_ascii=False),
          "إتقان المقطع كاملاً يفتح المقطع التالي")
    check((await mutoon.progress(STUDENT, "bq"))["pos"] == 5, "موضع الحفظ انتقل إلى البيت 6")
    await click(app, STUDENT, "MT:o:bq")
    check("MT:l:bq:5" in buttons_of(last(fake, STUDENT)), "«تابع الحفظ» من البيت 6")

    print("\n✍️ التسميع الكتابي")
    fake.reset()
    await click(app, STUDENT, "MT:w:bq")
    t = last(fake, STUDENT)["text"]
    m = await mutoon.get("bq")
    j = int(t.split("رقم ")[1].split("\n")[0]) - 1
    _, expected = mutoon.prompt_and_answer(m, j)
    from app.ui import normalize_ar
    await send(app, STUDENT, normalize_ar(expected))   # بلا تشكيل
    check("أحسنت" in last(fake, STUDENT)["text"], "الإجابة الصحيحة بلا تشكيل تُقبل")
    await click(app, STUDENT, "MT:w:bq")
    j = int(last(fake, STUDENT)["text"].split("رقم ")[1].split("\n")[0]) - 1
    await send(app, STUDENT, "كلام لا علاقة له بالبيت")
    check("يحتاج مراجعة" in last(fake, STUDENT)["text"], "الإجابة الخاطئة تُرفض")
    check(j in (await mutoon.progress(STUDENT, "bq"))["r"], "وتُضاف للمراجعة")
    await click(app, STUDENT, "MT:t:bq")
    check("مراجعة" in last(fake, STUDENT)["text"] and f"رقم {j + 1}" in last(fake, STUDENT)["text"],
          "التسميع الذاتي يبدأ بما يحتاج مراجعة")

    print("\n📑 الأبواب والنثر")
    await click(app, STUDENT, "MT:s:rh:0")
    check("بَابُ أَسْبَابِ المِيرَاثِ" in json.dumps(last(fake, STUDENT)["reply_markup"], ensure_ascii=False),
          "أبواب الرحبية")
    await click(app, STUDENT, "MT:l:aj:0")
    t = last(fake, STUDENT)["text"]
    check("الكَلَامُ: هُوَ اللَّفْظُ" in t and "1–3 من 190" in t, "الآجرومية: مقاطع من 3 جمل")
    await click(app, STUDENT, "MT:w:aj")
    t = last(fake, STUDENT)["text"]
    check("أكمل الجملة" in t or "احفظ" in t, "التسميع الكتابي للنثر: أكمل الجملة")

    print("\n🛠️ المشرف: إضافة متن")
    fake.reset()
    await click(app, OWNER, "A:mt")
    await click(app, OWNER, "A:mta")
    await send(app, OWNER, "منظومة تجريبية\nالمؤلف: فلان\n## الباب الأول\nالبيت الأول صدره ... وعجزه هنا\n"
                           "والبيت الثاني صدره *** وعجزه أيضا\nثالث الأبيات … وآخرها")
    check("3 بيتاً" in last(fake, OWNER)["text"], "أُضيف متن من 3 أبيات (فواصل مختلفة)")
    cm = next(x for x in await mutoon.all_matns() if x.custom)
    check(cm.is_nazm and cm.halves(1) == ("والبيت الثاني صدره", "وعجزه أيضا") and cm.sections, "تحليل الأبيات والأبواب")
    await click(app, STUDENT, f"MT:l:{cm.id}:0")
    check("البيت الأول صدره" in last(fake, STUDENT)["text"], "الطالب يرى المتن الجديد")
    await click(app, OWNER, f"A:mtx:{cm.id}")
    await click(app, OWNER, f"A:mtxok:{cm.id}")
    check(not any(x.custom for x in await mutoon.all_matns()), "حذف المتن المضاف")
    await click(app, OWNER, "A:mtx:bq")
    check((await mutoon.get("bq")) is not None, "المتون المدمجة لا تُحذف")

    print("\n⚖️ حاسبة المواريث")
    fake.reset()
    await click(app, STUDENT, "MW:start")
    await click(app, STUDENT, "MW:m:0")   # المتوفاة أنثى
    sp = json.dumps(last(fake, STUDENT)["reply_markup"], ensure_ascii=False)
    check("زوج" in sp and "MW:t:sp:husband" in sp and "wife" not in sp, "للمتوفاة: يظهر الزوج لا الزوجة")
    for d in ("MW:t:sp:husband", "MW:g:us", "MW:t:us:mother", "MW:t:us:grandfather", "MW:g:ik", "MW:+:ik:full_sister"):
        await click(app, STUDENT, d)
    check("زوج، أم، جد" in last(fake, STUDENT)["text"] and "أخت شقيقة" in last(fake, STUDENT)["text"], "ملخص الورثة")
    await click(app, STUDENT, "MW:amt")
    await send(app, STUDENT, "٢٧٠٠٠٠")
    check("270 000.00" in last(fake, STUDENT)["text"], "قيمة التركة (بالأرقام العربية)")
    await click(app, STUDENT, "MW:calc")
    r = last(fake, STUDENT)["text"]
    check("الأكدرية" in r and "80 000.00 دج" in r and "27" in r, "الأكدرية بالمبالغ: للجد 80000 دج من 270000")
    await click(app, STUDENT, "MW:new")
    await click(app, STUDENT, "MW:m:1")
    for _ in range(6):
        await click(app, STUDENT, "MW:+:sp:wife")
    check("زوجة ×4" in last(fake, STUDENT)["text"], "الزوجات لا يتجاوزن 4")
    await click(app, STUDENT, "MW:g:fu")
    await click(app, STUDENT, "MW:+:fu:son")
    await click(app, STUDENT, "MW:+:fu:daughter")
    await click(app, STUDENT, "MW:calc")
    r = last(fake, STUDENT)["text"]
    check("1/8" in r and "لكلٍّ 1/32" in r and "تصح من <b>96</b>" in r, "4 زوجات وابن وبنت: الثمن وتصح من 96")
    await click(app, STUDENT, "MW:calc")
    await click(app, STUDENT, "MW:new")
    await click(app, STUDENT, "MW:m:1")
    await click(app, STUDENT, "MW:calc")
    check(any("اختر الورثة" in (p.get("text") or "") for a, p in fake.calls if a == "answerCallbackQuery"),
          "الحساب دون ورثة يُنبَّه")

    errs = errors_reported(fake)
    probs = validate_calls(fake)
    check(not errs, "لا أخطاء غير معالجة" + (f": {errs[0][:300]}" if errs else ""))
    check(not probs, "HTML سليم" + (f": {probs[:2]}" if probs else ""))
    await app.stop()
    await app.shutdown()
    print("\n" + ("✅ كل اختبارات المتون والمواريث نجحت" if not failures else
                  f"❌ فشل {len(failures)}:\n- " + "\n- ".join(failures)))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

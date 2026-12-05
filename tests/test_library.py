"""اختبار المكتبة المصغّرة: الإدارة (أقسام، رفع، تعديل، اقتراح، نقل، حذف) وتصفّح الطالب والمساعد.

التشغيل:  python -m tests.test_library
"""

import os
import sys
import json
import asyncio

import httpx

os.environ["BOT_TOKEN"] = "123456:TEST"
os.environ.pop("UPSTASH_REDIS_REST_URL", None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.fake_telegram import FakeTelegram  # noqa: E402
from tests.test_e2e import (send, click, check, failures, seed_old, buttons_of, validate_calls,  # noqa: E402
                            errors_reported, STUDENT, STUDENT2, OWNER)
from tests.test_ai import FakeGemini  # noqa: E402
from app import library, catalog, users, config, ai_core  # noqa: E402
from app.handlers import post_init  # noqa: E402
import bot as bot_module  # noqa: E402


def last(fake, uid):
    return fake.sent_to(uid)[-1]


def kb_text(p):
    return json.dumps(p.get("reply_markup") or {}, ensure_ascii=False)


ERRS, PROBS = [], []


def reset(fake):
    """يحفظ الأخطاء ومشاكل HTML قبل مسح السجل."""
    ERRS.extend(errors_reported(fake))
    PROBS.extend(validate_calls(fake))
    fake.reset()


def doc(name, size, fid):
    return {"file_id": fid, "file_unique_id": fid + "u", "file_name": name, "file_size": size}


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

    print("\n🏛️ الأقسام الافتراضية")
    await library.load()
    names = [c["name"] for c in library.cats()]
    check(len(names) == 8 and names[0] == "🕋 العقيدة" and names[-1] == "🧾 المتون", "ثمانية أقسام بالترتيب")
    fiqh = next(c["id"] for c in library.cats() if "الفقه المالكي" in c["name"])
    lugha = next(c["id"] for c in library.cats() if "اللغة" in c["name"])

    reset(fake)
    await send(app, STUDENT, "/start")
    check("LB:h" in buttons_of(last(fake, STUDENT)), "زر المكتبة في الرئيسية")
    await click(app, STUDENT, "LB:h")
    check("قيد التجهيز" in last(fake, STUDENT)["text"], "المكتبة الفارغة تُعلم الطالب")

    cases = {0: "0 كتاب", 1: "كتاب واحد", 2: "كتابان", 3: "3 كتب", 10: "10 كتب", 11: "11 كتاباً",
             99: "99 كتاباً", 100: "100 كتاب", 102: "102 كتاب", 103: "103 كتب", 111: "111 كتاباً"}
    check(all(library.n_books(n) == t for n, t in cases.items()), "صيغة العدد مع «كتاب» صحيحة")
    check(library.n_downloads(5) == "5 تحميلات" and library.n_downloads(23) == "23 تحميلاً", "صيغة العدد مع «تحميل»")

    print("\n🛠️ الإدارة: الرفع")
    await send(app, OWNER, "/admin")
    check("A:lb" in buttons_of(last(fake, OWNER)), "زر إدارة المكتبة في اللوحة")
    await click(app, OWNER, "A:lb")
    await click(app, OWNER, f"A:lbc:{fiqh}:0")
    await click(app, OWNER, f"A:lbu:{fiqh}")
    check("رفع كتب إلى" in last(fake, OWNER)["text"] and "🌱 مبتدئ" in last(fake, OWNER)["text"],
          "وضع الرفع نشط والمستوى الافتراضي مبتدئ")
    await send(app, OWNER, None, document=doc("risala.pdf", 3_000_000, "F1"),
               caption="الرسالة — ابن أبي زيد القيرواني")
    await click(app, OWNER, "A:lbul")
    await click(app, OWNER, "A:lbul")
    check("🌳 متقدم" in last(fake, OWNER)["text"], "تغيير مستوى الرفع إلى متقدم")
    await send(app, OWNER, None, document=doc("Mukhtasar_Khalil.pdf", 40_000_000, "F2"),
               caption="مختصر خليل\nالمؤلف: خليل بن إسحاق")
    await click(app, OWNER, "A:lbul")
    await send(app, OWNER, None, document=doc("matn_al_akhdari.pdf", 500_000, "F3"))
    await send(app, OWNER, "نص عادي")
    check("وضع رفع الكتب" in last(fake, OWNER)["text"], "النص في وضع الرفع يُذكّر بإرسال ملف")
    await click(app, OWNER, "A:lbud")
    check("أُضيف <b>3</b> كتب" in last(fake, OWNER)["text"], "أُضيفت 3 كتب")
    bks = library.books_of(fiqh)
    r, k, a = bks
    check((r["title"], r["author"]) == ("الرسالة", "ابن أبي زيد القيرواني"), "العنوان والمؤلف من «—»")
    check((k["title"], k["author"]) == ("مختصر خليل", "خليل بن إسحاق"), "العنوان والمؤلف من سطرين")
    check(a["title"] == "matn al akhdari" and a["author"] == "", "بلا تعليق: العنوان من اسم الملف")
    check((r["level"], k["level"], a["level"]) == ("1", "3", ""), "كل كتاب أخذ مستوى الرفع وقت إرساله")

    print("\n🛠️ الإدارة: التعديل")
    await click(app, OWNER, f"A:lbt:{a['id']}")
    await send(app, OWNER, "متن الأخضري")
    await click(app, OWNER, f"A:lbau:{a['id']}")
    await send(app, OWNER, "عبد الرحمن الأخضري")
    a = library.book(a["id"])
    check((a["title"], a["author"]) == ("متن الأخضري", "عبد الرحمن الأخضري"), "تعديل العنوان والمؤلف")
    await click(app, OWNER, f"A:lbl:{a['id']}")
    check(library.book(a["id"])["level"] == "1", "المستوى: مبتدئ")
    year1 = catalog.children("root")[0]
    await click(app, OWNER, f"A:lby:{a['id']}")
    await click(app, OWNER, f"A:lbyt:{a['id']}:{year1['id']}")
    check(year1["id"] in library.book(a["id"])["years"], "اقتُرح للسنة الأولى")
    await click(app, OWNER, f"A:lbm:{k['id']}")
    await click(app, OWNER, f"A:lbmv:{k['id']}:{lugha}")
    await click(app, OWNER, f"A:lbm:{k['id']}")
    await click(app, OWNER, f"A:lbmv:{k['id']}:{fiqh}")
    check(library.book(k["id"])["cat"] == fiqh and k["id"] in library.cat(fiqh)["items"]
          and k["id"] not in library.cat(lugha)["items"], "النقل بين الأقسام ذهاباً وإياباً")

    await click(app, OWNER, "A:lba")
    await send(app, OWNER, "🌿 الرقائق والآداب")
    rq = next((c for c in library.cats() if "الرقائق" in c["name"]), None)
    check(rq is not None, "إضافة قسم جديد")
    await click(app, OWNER, f"A:lbx:{fiqh}")
    check(library.cat(fiqh) is not None, "القسم غير الفارغ لا يُحذف")
    await click(app, OWNER, f"A:lbx:{rq['id']}")
    check(library.cat(rq["id"]) is not None, "حذف القسم يطلب تأكيداً")
    await click(app, OWNER, f"A:lbxok:{rq['id']}")
    check(library.cat(rq["id"]) is None, "القسم الفارغ يُحذف")

    print("\n👤 الطالب")
    reset(fake)
    await users.set_profile(STUDENT, year=year1["id"])
    await click(app, STUDENT, "LB:h")
    h = last(fake, STUDENT)
    check("<b>3</b> كتب" in h["text"] and "الفقه المالكي (3)" in kb_text(h), "عدد الكتب في المكتبة والقسم")
    check("LB:rec" in buttons_of(h), "زر «مقترح لسنتك» يظهر لمن اقتُرح لسنته كتاب")
    await click(app, STUDENT, "LB:rec")
    check(f"LB:b:{a['id']}" in buttons_of(last(fake, STUDENT)), "المقترح يعرض متن الأخضري")
    def books_on_screen():
        return [b for b in buttons_of(last(fake, STUDENT)) if b.startswith("LB:b:")]
    await click(app, STUDENT, f"LB:c:{fiqh}")
    lv = last(fake, STUDENT)
    check([d for d in buttons_of(lv) if d.startswith("LB:l:")][:3] == [f"LB:l:{fiqh}:{x}:0" for x in "123"]
          and "مبتدئ (2)" in kb_text(lv) and "متوسط (0)" in kb_text(lv) and "متقدم (1)" in kb_text(lv),
          "القسم يعرض المستويات الثلاثة بأعدادها")
    check(f"LB:l:{fiqh}:n:0" not in buttons_of(lv), "لا زر «دون تصنيف» حين تكون كل الكتب مصنّفة")
    await click(app, STUDENT, f"LB:l:{fiqh}:1:0")
    check(set(books_on_screen()) == {f"LB:b:{r['id']}", f"LB:b:{a['id']}"}, "المبتدئ: الرسالة والأخضري")
    await click(app, STUDENT, f"LB:l:{fiqh}:3:0")
    check(books_on_screen() == [f"LB:b:{k['id']}"], "المتقدم: مختصر خليل")
    await click(app, STUDENT, f"LB:l:{fiqh}:2:0")
    check(not books_on_screen() and "لا كتب في هذا المستوى" in last(fake, STUDENT)["text"], "المتوسط فارغ")
    await click(app, STUDENT, f"LB:l:{fiqh}:a:0")
    check(len(books_on_screen()) == 3, "«كل كتب القسم»")
    await click(app, STUDENT, f"LB:c:{fiqh}:0")
    check("اختر المستوى" in last(fake, STUDENT)["text"], "الأزرار القديمة للقسم ما زالت تعمل")
    await click(app, STUDENT, f"LB:b:{r['id']}")
    card = last(fake, STUDENT)
    check("ابن أبي زيد" in card["text"] and f"LB:q:{r['id']}" in buttons_of(card), "بطاقة الكتاب وزر «اسأل»")
    check(f"LB:l:{fiqh}:1:0" in buttons_of(card), "الرجوع من البطاقة إلى مستوى الكتاب")
    await click(app, STUDENT, f"LB:b:{k['id']}")
    check(f"LB:q:{k['id']}" not in buttons_of(last(fake, STUDENT)), "لا «اسأل» للكتاب الأكبر من 18MB")

    reset(fake)
    await click(app, STUDENT, f"LB:d:{r['id']}")
    sent = [p for a_, p in fake.calls if a_ == "sendDocument"]
    check(len(sent) == 1 and sent[0]["document"] == "F1", "التحميل يرسل ملف الكتاب")
    check(await library.downloads(r["id"]) == 1, "عُدّ التحميل")

    await click(app, STUDENT, "LB:s")
    await send(app, STUDENT, "القيرواني")
    check(f"LB:b:{r['id']}" in buttons_of(last(fake, STUDENT)), "البحث باسم المؤلف")
    await click(app, STUDENT, "LB:s")
    await send(app, STUDENT, "كتاب غير موجود")
    check("لا كتاب" in last(fake, STUDENT)["text"], "البحث بلا نتائج")
    await click(app, STUDENT, "LB:new")
    check(len([b for b in buttons_of(last(fake, STUDENT)) if b.startswith("LB:b:")]) == 3, "أحدث الكتب")

    print("\n🤖 اسأل عن الكتاب")
    n0 = gem.calls()
    await click(app, STUDENT, f"LB:q:{r['id']}")
    check("اسأل عن الكتاب" in last(fake, STUDENT)["text"], "وضع السؤال عن الكتاب")
    await send(app, STUDENT, "ما فرائض الوضوء؟")
    ans = last(fake, STUDENT)
    check(gem.calls() == n0 + 1 and "الطهارة" in ans["text"], "المساعد أجاب من ملف الكتاب")
    body = gem.requests[-1][1]
    check(any("inline_data" in p for p in body["contents"][0]["parts"]), "ملف الكتاب أُرسل إلى المساعد")
    check("الكتاب" in json.dumps(body.get("systemInstruction", {}), ensure_ascii=False), "التعليمات تخص الكتاب")
    check(f"LB:b:{r['id']}" in buttons_of(ans), "الرد فيه زر العودة للكتاب")

    print("\n🗑️ الحذف")
    await click(app, OWNER, f"A:lbd:{a['id']}")
    await click(app, OWNER, f"A:lbdok:{a['id']}")
    check(library.book(a["id"]) is None and a["id"] not in library.cat(fiqh)["items"], "حذف الكتاب")
    reset(fake)
    await click(app, STUDENT, f"LB:b:{a['id']}")
    check(any(a_ == "answerCallbackQuery" and "لم يعد موجوداً" in (p.get("text") or "")
              for a_, p in fake.calls), "زر كتاب محذوف لا يسبب خطأ")

    print("\n🔒 الصلاحيات والتخزين")
    reset(fake)
    await click(app, STUDENT, f"A:lbx:{fiqh}")
    check(library.cat(fiqh) is not None, "الطالب لا يصل لإدارة المكتبة")
    library.reset_cache()
    await library.load()
    check(library.count() == 2 and library.book(r["id"])["author"] == "ابن أبي زيد القيرواني",
          "الفهرس محفوظ في التخزين")

    reset(fake)
    errs, probs = ERRS, PROBS
    check(not errs, "لا أخطاء غير معالجة" + (f": {errs[0][:300]}" if errs else ""))
    check(not probs, "HTML سليم والأزرار ضمن 64 بايت" + (f": {probs[:2]}" if probs else ""))
    await app.stop()
    await app.shutdown()
    print("\n" + ("✅ كل اختبارات المكتبة نجحت" if not failures else
                  f"❌ فشل {len(failures)}:\n- " + "\n- ".join(failures)))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

"""اختبار محرّك المواريث بمسائل معروفة الحلّ (مذهب مالك).

التشغيل:  python -m tests.test_inheritance
"""

import os
import sys
from fractions import Fraction as F

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.inheritance import compute  # noqa: E402

CASES = [
    # (الوصف، الورثة، جنس المتوفى ذكر؟، النتيجة المتوقعة: {مفتاح: نصيب المجموعة}، أصل، عول، تصح)
    ("العمرية 1: زوج وأب وأم", {"husband": 1, "father": 1, "mother": 1}, False,
     {"husband": F(1, 2), "mother": F(1, 6), "father": F(1, 3)}, 6, 0, 6),
    ("العمرية 2: زوجة وأب وأم", {"wife": 1, "father": 1, "mother": 1}, True,
     {"wife": F(1, 4), "mother": F(1, 4), "father": F(1, 2)}, 4, 0, 4),
    ("الأم مع الجد لا عمرية: زوج وجد وأم", {"husband": 1, "grandfather": 1, "mother": 1}, False,
     {"husband": F(1, 2), "mother": F(1, 3), "grandfather": F(1, 6)}, 6, 0, 6),
    ("عول إلى 8: زوج وشقيقتان وأم", {"husband": 1, "full_sister": 2, "mother": 1}, False,
     {"husband": F(3, 8), "full_sister": F(4, 8), "mother": F(1, 8)}, 6, 8, 8),
    ("أم الفروخ: عول إلى 10", {"husband": 1, "mother": 1, "full_sister": 2, "mat_brother": 2}, False,
     {"husband": F(3, 10), "mother": F(1, 10), "full_sister": F(4, 10), "mat_brother": F(2, 10)}, 6, 10, 10),
    ("المنبرية: عول 24 إلى 27", {"wife": 1, "daughter": 2, "father": 1, "mother": 1}, True,
     {"wife": F(3, 27), "daughter": F(16, 27), "father": F(4, 27), "mother": F(4, 27)}, 24, 27, 27),
    ("المشرّكة", {"husband": 1, "mother": 1, "mat_brother": 2, "full_brother": 1}, False,
     {"husband": F(1, 2), "mother": F(1, 6), "mat_brother": F(2, 9), "full_brother": F(1, 9)}, None, 0, 18),
    ("الأكدرية", {"husband": 1, "mother": 1, "grandfather": 1, "full_sister": 1}, False,
     {"husband": F(9, 27), "mother": F(6, 27), "grandfather": F(8, 27), "full_sister": F(4, 27)}, 6, 9, 27),
    ("جد وأخ شقيق: المقاسمة", {"grandfather": 1, "full_brother": 1}, True,
     {"grandfather": F(1, 2), "full_brother": F(1, 2)}, None, 0, 2),
    ("جد و3 إخوة: ثلث المال", {"grandfather": 1, "full_brother": 3}, True,
     {"grandfather": F(1, 3), "full_brother": F(2, 3)}, None, 0, 9),
    ("أم وجد وأخ: المقاسمة بعد الأم", {"mother": 1, "grandfather": 1, "full_brother": 1}, True,
     {"mother": F(1, 3), "grandfather": F(1, 3), "full_brother": F(1, 3)}, None, 0, 3),
    ("عشرية زيد: جد وشقيقة وأخ لأب (المعادّة)", {"grandfather": 1, "full_sister": 1, "pat_brother": 1}, True,
     {"grandfather": F(2, 5), "full_sister": F(1, 2), "pat_brother": F(1, 10)}, None, 0, 10),
    ("جد وشقيق وأخ لأب: يحجب الشقيق الأخ لأب بعد المعادّة", {"grandfather": 1, "full_brother": 1, "pat_brother": 1}, True,
     {"grandfather": F(1, 3), "full_brother": F(2, 3)}, None, 0, 3),
    ("جد وبنت وأخ شقيق", {"grandfather": 1, "daughter": 1, "full_brother": 1}, True,
     {"daughter": F(1, 2), "grandfather": F(1, 4), "full_brother": F(1, 4)}, None, 0, 4),
    ("بنت وبنت ابن وشقيقة (عصبة مع الغير)", {"daughter": 1, "sons_daughter": 1, "full_sister": 1}, True,
     {"daughter": F(1, 2), "sons_daughter": F(1, 6), "full_sister": F(1, 3)}, 6, 0, 6),
    ("بنتان وبنت ابن وابن ابن", {"daughter": 2, "sons_daughter": 1, "sons_son": 1}, True,
     {"daughter": F(2, 3), "sons_son": F(2, 9), "sons_daughter": F(1, 9)}, None, 0, 9),
    ("زوجة وابن وبنت", {"wife": 1, "son": 1, "daughter": 1}, True,
     {"wife": F(1, 8), "son": F(7, 12), "daughter": F(7, 24)}, 8, 0, 24),
    ("الرد: أم وبنت", {"mother": 1, "daughter": 1}, True,
     {"daughter": F(3, 4), "mother": F(1, 4)}, 6, 0, 4),
    ("الرد مع زوج: زوج وبنت", {"husband": 1, "daughter": 1}, False,
     {"husband": F(1, 4), "daughter": F(3, 4)}, 4, 0, 4),
    ("الأم مع جمع الإخوة المحجوبين: أب وأم وأخوان", {"father": 1, "mother": 1, "full_brother": 2}, True,
     {"mother": F(1, 6), "father": F(5, 6)}, 6, 0, 6),
    ("الأب يحجب الجدة لأب", {"gm_mother": 1, "gm_father": 1, "father": 1}, True,
     {"gm_mother": F(1, 6), "father": F(5, 6)}, 6, 0, 6),
    ("جدتان تشتركان في السدس مع ابن", {"gm_mother": 1, "gm_father": 1, "son": 1}, True,
     {"gm_mother": F(1, 12), "gm_father": F(1, 12), "son": F(5, 6)}, None, 0, 12),
    ("زوجة وشقيق وأخ لأب", {"wife": 1, "full_brother": 1, "pat_brother": 1}, True,
     {"wife": F(1, 4), "full_brother": F(3, 4)}, 4, 0, 4),
    ("بنت وعم", {"daughter": 1, "full_uncle": 1}, True,
     {"daughter": F(1, 2), "full_uncle": F(1, 2)}, 2, 0, 2),
    ("شقيقة وأخت لأب: تكملة الثلثين + عم", {"full_sister": 1, "pat_sister": 1, "full_uncle": 1}, True,
     {"full_sister": F(1, 2), "pat_sister": F(1, 6), "full_uncle": F(1, 3)}, 6, 0, 6),
    ("أب وبنت: سدس + تعصيب", {"father": 1, "daughter": 1}, True,
     {"daughter": F(1, 2), "father": F(1, 2)}, 6, 0, 2),
    ("الجد يرجع إلى السدس مع العول: زوج وبنتان وجد وشقيق", {"husband": 1, "daughter": 2, "grandfather": 1, "full_brother": 1}, False,
     {"husband": F(3, 13), "daughter": F(8, 13), "grandfather": F(2, 13)}, None, 0, 13),
    ("جد وشقيقة: المقاسمة", {"grandfather": 1, "full_sister": 1}, True,
     {"grandfather": F(2, 3), "full_sister": F(1, 3)}, None, 0, 3),
    ("أم وجد وشقيقتان", {"mother": 1, "grandfather": 1, "full_sister": 2}, True,
     {"mother": F(1, 6), "grandfather": F(5, 12), "full_sister": F(5, 12)}, None, 0, 24),
    ("ابن وحده", {"son": 3}, True, {"son": F(1)}, None, 0, 3),
    ("زوج وشقيقة: النصفان", {"husband": 1, "full_sister": 1}, False,
     {"husband": F(1, 2), "full_sister": F(1, 2)}, 2, 0, 2),
    ("شقيقتان وأخ لأب وأخت لأب", {"full_sister": 2, "pat_brother": 1, "pat_sister": 1}, True,
     {"full_sister": F(2, 3), "pat_brother": F(2, 9), "pat_sister": F(1, 9)}, None, 0, 9),
    ("رد على الأم والإخوة لأم", {"mother": 1, "mat_brother": 1, "mat_sister": 1}, True,
     {"mother": F(1, 3), "mat_brother": F(1, 3), "mat_sister": F(1, 3)}, None, 0, 3),
    ("بنت وأخ لأم: الأخ لأم محجوب بالفرع", {"daughter": 1, "mat_brother": 1, "full_cousin": 1}, True,
     {"daughter": F(1, 2), "full_cousin": F(1, 2)}, 2, 0, 2),
]


def main():
    fails = 0
    r = compute({"wife": 1}, True)
    ok = r.unassigned == F(3, 4) and "ذوي الأرحام" in r.remainder_note
    print(("  ✅" if ok else "  ❌") + " زوجة وحدها: الباقي بلا مستحق مع تنبيه")
    fails += 0 if ok else 1
    from app.inheritance import format_result
    txt = format_result(compute({"husband": 1, "mother": 1, "grandfather": 1, "full_sister": 1}, False), 270000)
    ok = "80 000.00 دج" in txt and "الأكدرية" in txt
    print(("  ✅" if ok else "  ❌") + " العرض بالمبالغ (270000 دج: للجد 80000)")
    fails += 0 if ok else 1
    for desc, heirs, male, expect, base, awl, final in CASES:
        r = compute(heirs, male)
        got = {s.key: s.total for s in r.heirs()}
        ok = got == expect and r.final_base == final and (awl == 0 or r.awl_to == awl) \
            and (base is None or r.base == base)
        if ok:
            print(f"  ✅ {desc}")
        else:
            fails += 1
            print(f"  ❌ {desc}\n     متوقع: {expect} أصل={base} عول={awl} تصح={final}"
                  f"\n     النتيجة: {got} أصل={r.base} عول={r.awl_to} تصح={r.final_base}"
                  f"\n     محجوب: {[(s.key, s.blocked_by) for s in r.blocked()]}")
    print("\n" + ("✅ كل مسائل المواريث صحيحة" if not fails else f"❌ {fails} مسائل خاطئة"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

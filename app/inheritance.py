# ================================================================
#  inheritance.py — محرّك حساب المواريث على مذهب الإمام مالك
#  ─────────────────────────────────────────────────────────────
#  يحسب: الفروض، التعصيب (بالنفس وبالغير ومع الغير)، الحجب،
#  العول، الرد (على غير الزوجين)، التأصيل والتصحيح.
#  ويعالج المسائل الملقّبة: العُمَريّتين (الغرّاوين)، المُشرَّكة،
#  الأكدرية، والجدّ مع الإخوة على مذهب زيد (المقاسمة/ثلث الكل/
#  ثلث الباقي/السدس، والمعادّة) — وهو مذهب مالك.
#  الحساب بالكسور الدقيقة (Fraction) فلا أخطاء تقريب.
# ================================================================

from dataclasses import dataclass, field
from fractions import Fraction as F
from math import lcm

# المفتاح ← (الاسم المفرد، الحد الأقصى للعدد)
HEIRS = {
    "husband": ("زوج", 1), "wife": ("زوجة", 4),
    "son": ("ابن", 20), "daughter": ("بنت", 20),
    "sons_son": ("ابن ابن", 20), "sons_daughter": ("بنت ابن", 20),
    "father": ("أب", 1), "mother": ("أم", 1),
    "grandfather": ("جد (أبو الأب)", 1),
    "gm_mother": ("جدة لأم (أم الأم)", 1), "gm_father": ("جدة لأب (أم الأب)", 1),
    "full_brother": ("أخ شقيق", 20), "full_sister": ("أخت شقيقة", 20),
    "pat_brother": ("أخ لأب", 20), "pat_sister": ("أخت لأب", 20),
    "mat_brother": ("أخ لأم", 20), "mat_sister": ("أخت لأم", 20),
    "full_nephew": ("ابن أخ شقيق", 20), "pat_nephew": ("ابن أخ لأب", 20),
    "full_uncle": ("عم شقيق", 20), "pat_uncle": ("عم لأب", 20),
    "full_cousin": ("ابن عم شقيق", 20), "pat_cousin": ("ابن عم لأب", 20),
}

MALE = {"husband", "son", "sons_son", "father", "grandfather", "full_brother", "pat_brother",
        "mat_brother", "full_nephew", "pat_nephew", "full_uncle", "pat_uncle", "full_cousin", "pat_cousin"}


@dataclass
class Share:
    key: str
    count: int
    total: F = F(0)            # نصيب المجموعة من التركة
    basis: str = ""            # سبب الإرث (فرض كذا / تعصيب ...)
    blocked_by: str = ""       # إن كان محجوباً

    @property
    def name(self):
        return HEIRS[self.key][0]

    @property
    def each(self) -> F:
        return self.total / self.count if self.count else F(0)


@dataclass
class Result:
    shares: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    base: int = 0              # أصل المسألة
    awl_to: int = 0            # عالت إلى
    radd: bool = False
    final_base: int = 0        # تصح من
    remainder_note: str = ""   # إن بقي شيء بلا مستحق
    unassigned: F = F(0)

    def heirs(self):
        return [s for s in self.shares if not s.blocked_by and s.total > 0]

    def blocked(self):
        return [s for s in self.shares if s.blocked_by]


def _frac(x) -> str:
    x = F(x)
    return f"{x.numerator}/{x.denominator}" if x.denominator != 1 else str(x.numerator)


def compute(h: dict, deceased_male: bool = True) -> Result:
    """h: {المفتاح: العدد}. يعيد Result بالأنصبة النهائية."""
    n = {k: max(0, int(h.get(k, 0) or 0)) for k in HEIRS}
    if deceased_male:
        n["husband"] = 0
    else:
        n["wife"] = 0
    for k, (_, mx) in HEIRS.items():
        n[k] = min(n[k], mx)

    res = Result()
    shares = {k: Share(k, n[k]) for k in HEIRS if n[k] > 0}
    res.shares = list(shares.values())
    if not shares:
        return res

    def block(k, by):
        if k in shares and not shares[k].blocked_by:
            shares[k].blocked_by = by

    sons, daughters = n["son"], n["daughter"]
    ss, sd = n["sons_son"], n["sons_daughter"]
    male_desc = sons + ss > 0
    female_desc = daughters + sd > 0
    any_desc = male_desc or female_desc
    father, grandfather = n["father"] > 0, n["grandfather"] > 0
    siblings_all = sum(n[k] for k in ("full_brother", "full_sister", "pat_brother", "pat_sister",
                                      "mat_brother", "mat_sister"))

    # ── الحجب ────────────────────────────────────────────────
    if sons:
        block("sons_son", "الابن")
        block("sons_daughter", "الابن")
    if father:
        block("grandfather", "الأب")
        block("gm_father", "الأب")
    if n["mother"]:
        block("gm_mother", "الأم")
        block("gm_father", "الأم")
    if sons or ss or father:
        by = "الابن" if sons else ("ابن الابن" if ss else "الأب")
        for k in ("full_brother", "full_sister", "pat_brother", "pat_sister"):
            block(k, by)
    if any_desc or father or grandfather:
        by = "الفرع الوارث" if any_desc else ("الأب" if father else "الجد")
        block("mat_brother", by)
        block("mat_sister", by)
    # بنات الابن مع بنتين فأكثر ولا معصّب
    if daughters >= 2 and not ss:
        block("sons_daughter", "استغراق البنات الثلثين")
    # العصبات البعيدة: يحجبها كل أقرب منها (يُكمل لاحقاً عند التعصيب)

    alive = lambda k: k in shares and not shares[k].blocked_by  # noqa: E731

    furud: dict[str, F] = {}

    def fard(k, v, basis):
        furud[k] = F(v)
        shares[k].basis = basis

    # ── الزوجان ──
    if alive("husband"):
        fard("husband", F(1, 4) if any_desc else F(1, 2), "فرض الربع لوجود الفرع الوارث" if any_desc else "فرض النصف لعدم الفرع الوارث")
    if alive("wife"):
        b = "الثمن لوجود الفرع الوارث" if any_desc else "الربع لعدم الفرع الوارث"
        fard("wife", F(1, 8) if any_desc else F(1, 4), ("فرض " + b) + (" (يشتركن فيه)" if n["wife"] > 1 else ""))

    # ── البنات وبنات الابن ──
    if alive("daughter") and not sons:
        fard("daughter", F(1, 2) if daughters == 1 else F(2, 3),
             "فرض النصف لانفرادها وعدم المعصّب" if daughters == 1 else "فرض الثلثين لتعددهن وعدم المعصّب")
    if alive("sons_daughter") and not ss:
        if daughters == 0:
            fard("sons_daughter", F(1, 2) if sd == 1 else F(2, 3),
                 "فرض النصف" if sd == 1 else "فرض الثلثين")
        elif daughters == 1:
            fard("sons_daughter", F(1, 6), "فرض السدس تكملةً للثلثين مع البنت")

    # ── الأم ──
    umariyya = False
    if alive("mother"):
        if any_desc or siblings_all >= 2:
            fard("mother", F(1, 6), "فرض السدس " + ("لوجود الفرع الوارث" if any_desc else "لوجود جمع من الإخوة"))
        elif father and (n["husband"] or n["wife"]):
            umariyya = True  # تُحسب بعد الزوج
        else:
            fard("mother", F(1, 3), "فرض الثلث لعدم الفرع الوارث وعدم جمع الإخوة")

    # ── الجدات ──
    gms = [k for k in ("gm_mother", "gm_father") if alive(k)]
    if gms:
        for k in gms:
            fard(k, F(1, 6) / len(gms), "فرض السدس" + (" (تشتركان فيه)" if len(gms) > 1 else ""))

    # ── الإخوة لأم ──
    mat_n = (n["mat_brother"] if alive("mat_brother") else 0) + (n["mat_sister"] if alive("mat_sister") else 0)
    mat_total = F(1, 6) if mat_n == 1 else (F(1, 3) if mat_n > 1 else F(0))

    # ── الأب ──
    if alive("father"):
        if male_desc:
            fard("father", F(1, 6), "فرض السدس لوجود الفرع الوارث الذكر")
        elif female_desc:
            fard("father", F(1, 6), "فرض السدس + الباقي تعصيباً لوجود الفرع الوارث الأنثى")

    # ── الجد ──
    gf_with_sibs = False
    if alive("grandfather"):
        sib_for_gf = sum(n[k] for k in ("full_brother", "full_sister", "pat_brother", "pat_sister")
                         if alive(k))
        if male_desc:
            fard("grandfather", F(1, 6), "فرض السدس لوجود الفرع الوارث الذكر")
        elif sib_for_gf:
            gf_with_sibs = True
        elif female_desc:
            fard("grandfather", F(1, 6), "فرض السدس + الباقي تعصيباً لوجود الفرع الوارث الأنثى")

    # ── العمريتان ──
    if umariyya:
        spouse = furud.get("husband", F(0)) + furud.get("wife", F(0))
        fard("mother", (1 - spouse) / 3, "ثلث الباقي بعد فرض الزوج (المسألة العُمَرية)")
        res.notes.append("مسألة عُمَرية (غرّاوية): للأم ثلث الباقي بعد نصيب الزوج، لا ثلث التركة.")

    # ── المشرّكة ──
    mushtaraka = (mat_n >= 2 and alive("full_brother") and not any_desc and not father
                  and not grandfather and (alive("husband"))
                  and (alive("mother") or gms))
    if mat_n:
        for k in ("mat_brother", "mat_sister"):
            if alive(k):
                shares[k].basis = ("فرض السدس" if mat_n == 1 else "فرض الثلث يقتسمونه بالسوية ذكوراً وإناثاً")

    # ── الأخوات الشقيقات ولأب (فرضاً) إن لم يكن معصّب ولا جد ──
    full_sis_asaba_ghayr = False
    pat_sis_asaba_ghayr = False
    if not gf_with_sibs:
        if alive("full_sister") and not alive("full_brother"):
            if female_desc:
                full_sis_asaba_ghayr = True
                shares["full_sister"].basis = "عصبة مع الغير (مع البنات)"
            else:
                fard("full_sister", F(1, 2) if n["full_sister"] == 1 else F(2, 3),
                     "فرض النصف" if n["full_sister"] == 1 else "فرض الثلثين")
        if full_sis_asaba_ghayr:
            block("pat_brother", "الأخت الشقيقة العاصبة مع الغير")
            block("pat_sister", "الأخت الشقيقة العاصبة مع الغير")
        if alive("full_brother"):
            block("pat_brother", "الأخ الشقيق")
            block("pat_sister", "الأخ الشقيق")
        if alive("pat_sister") and not alive("pat_brother"):
            if female_desc:
                pat_sis_asaba_ghayr = True
                shares["pat_sister"].basis = "عصبة مع الغير (مع البنات)"
            elif alive("full_sister") and n["full_sister"] >= 2:
                block("pat_sister", "استغراق الشقيقات الثلثين")
            elif alive("full_sister"):
                fard("pat_sister", F(1, 6), "فرض السدس تكملةً للثلثين مع الأخت الشقيقة")
            else:
                fard("pat_sister", F(1, 2) if n["pat_sister"] == 1 else F(2, 3),
                     "فرض النصف" if n["pat_sister"] == 1 else "فرض الثلثين")

    if mat_n:
        furud["__mat__"] = mat_total

    # ── الأكدرية ──
    akdariyya = (gf_with_sibs and alive("husband") and alive("mother") and not any_desc
                 and sum(n[k] for k in ("full_brother", "pat_brother")) == 0
                 and (n["full_sister"] + n["pat_sister"]) == 1 and not gms)
    if akdariyya:
        sis = "full_sister" if n["full_sister"] else "pat_sister"
        # 6 → تعول إلى 9 → يجمع الجد والأخت 4 يقتسمانها للذكر مثل حظ الأنثيين → 27
        shares["husband"].total, shares["husband"].basis = F(9, 27), "فرض النصف (عائل)"
        shares["mother"].total, shares["mother"].basis = F(6, 27), "فرض الثلث (عائل)"
        shares["grandfather"].total = F(8, 27)
        shares["grandfather"].basis = "السدس فرضاً ثم يقاسم الأخت (الأكدرية)"
        shares[sis].total = F(4, 27)
        shares[sis].basis = "النصف فرضاً ثم تقاسم الجد (الأكدرية)"
        res.notes.append("المسألة الأكدرية: أصلها 6 وتعول إلى 9، ثم يُضمّ نصيب الجد والأخت (4) "
                         "ويُقسم بينهما للذكر مثل حظ الأنثيين، فتصح من 27.")
        res.base, res.awl_to, res.final_base = 6, 9, 27
        _finalize_meta(res, keep_base=True)
        return res

    # ── مجموع الفروض والعول ──
    fixed = {k: v for k, v in furud.items()}
    total_fixed = sum(fixed.values(), F(0))

    # ── الجد مع الإخوة (مذهب زيد) ──
    if gf_with_sibs:
        others = total_fixed
        R = 1 - others
        units = 2 + 2 * (n["full_brother"] if alive("full_brother") else 0) \
            + (n["full_sister"] if alive("full_sister") else 0) \
            + 2 * (n["pat_brother"] if alive("pat_brother") else 0) \
            + (n["pat_sister"] if alive("pat_sister") else 0)
        muq = R * F(2, units)
        options = {"المقاسمة": muq}
        if others == 0:
            options["ثلث جميع المال"] = F(1, 3)
        else:
            options["ثلث الباقي"] = R / 3
            options["سدس جميع المال"] = F(1, 6)
        best_name = max(options, key=lambda k: options[k])
        G = options[best_name]
        if R <= F(1, 6) and others:
            G, best_name = F(1, 6), "سدس جميع المال"
        shares["grandfather"].basis = f"الأحظّ له: {best_name} (مذهب زيد في الجد مع الإخوة)"
        fixed["grandfather"] = G
        S = max(F(0), R - G)
        res.notes.append("الجد مع الإخوة: قورن بين " + "، ".join(
            f"{k} ({_frac(v)})" for k, v in options.items()) + f" — فأخذ {best_name}.")
        if alive("pat_brother") or alive("pat_sister"):
            if alive("full_brother") or alive("full_sister"):
                res.notes.append("المعادّة: عُدّ الإخوة لأب على الجد ثم رجع الأشقاء بما في أيديهم.")
        _sibs_with_gf(shares, n, alive, S, female_desc, fixed, res)
        total_fixed = sum(fixed.values(), F(0))

    # ── المشرّكة: يشترك الأشقاء مع الإخوة لأم في الثلث ──
    if mushtaraka and total_fixed >= 1:
        heads = mat_n + (n["full_brother"] if alive("full_brother") else 0) \
            + (n["full_sister"] if alive("full_sister") else 0)
        per = F(1, 3) / heads
        for k in ("mat_brother", "mat_sister", "full_brother", "full_sister"):
            if alive(k):
                shares[k].total = per * n[k]
                shares[k].basis = "يشتركون في الثلث بالسوية (المسألة المشرّكة)"
        fixed.pop("__mat__", None)
        fixed.pop("full_sister", None)
        for k in ("mat_brother", "mat_sister", "full_brother", "full_sister"):
            if alive(k):
                fixed[k] = shares[k].total
        total_fixed = sum(fixed.values(), F(0))
        res.notes.append("المسألة المشرّكة (الحمارية): استُغرقت الفروض، فشُرِّك الإخوة الأشقاء "
                         "مع الإخوة لأم في الثلث، ذكورُهم وإناثُهم سواء.")

    # ── أصل المسألة والعول ──
    fard_vals = [v for v in fixed.values() if v > 0]
    if fard_vals:
        res.base = lcm(*[v.denominator for v in fard_vals])
        if total_fixed > 1:
            res.awl_to = int(total_fixed * res.base)

    scale = F(1)
    if total_fixed > 1:
        scale = 1 / total_fixed
        res.notes.append("المسألة عائلة: زادت الفروض على التركة فنقصت الأنصبة بنسبها.")

    def apply_fixed():
        for k, v in fixed.items():
            if k == "__mat__":
                mk = [x for x in ("mat_brother", "mat_sister") if alive(x)]
                for x in mk:
                    shares[x].total = v * scale * F(n[x], mat_n)
            elif k in shares:
                shares[k].total = v * scale
    apply_fixed()

    remainder = max(F(0), 1 - total_fixed)

    # ── التعصيب ──
    if remainder > 0 and not gf_with_sibs:
        took = _asaba(shares, n, alive, remainder, full_sis_asaba_ghayr, pat_sis_asaba_ghayr, block)
        if took:
            remainder = F(0)
    elif gf_with_sibs:
        remainder = max(F(0), 1 - sum(s.total for s in shares.values() if not s.blocked_by))
        # من بعد الجد: العصبات البعيدة محجوبة بالجد والإخوة
        for k in ("full_nephew", "pat_nephew", "full_uncle", "pat_uncle", "full_cousin", "pat_cousin"):
            block(k, "الجد والإخوة")

    # ── الرد ──
    if remainder > 0:
        radd_keys = [k for k, s in shares.items() if not s.blocked_by and s.total > 0
                     and k not in ("husband", "wife")]
        if radd_keys:
            spouse_total = sum((shares[k].total for k in ("husband", "wife") if k in shares
                                and not shares[k].blocked_by), F(0))
            pool = 1 - spouse_total
            base_sum = sum((shares[k].total for k in radd_keys), F(0))
            for k in radd_keys:
                shares[k].total = shares[k].total / base_sum * pool
                if "الرد" not in shares[k].basis:
                    shares[k].basis += " + الرد"
            res.radd = True
            res.notes.append("الرد: بقي فائض ولا عاصب، فرُدّ على أصحاب الفروض غير الزوجين بنسبة فروضهم "
                             "(وهو المعمول به عند متأخري المالكية لعدم انتظام بيت المال).")
        else:
            res.unassigned = remainder
            res.remainder_note = ("بقي من التركة " + _frac(remainder) + " بلا عاصب ولا صاحب فرض يُرد عليه: "
                                  "يكون لذوي الأرحام إن وُجدوا، وإلا فلبيت المال (ويُرد على الزوج عند انعدام "
                                  "غيره في العمل المعاصر) — راجع أستاذ المادة في هذه الحالة.")

    # العصبات البعيدة غير المحجوبة بلا نصيب: محجوبة بمن هو أقرب
    for k, s in shares.items():
        if not s.blocked_by and s.total == 0:
            s.blocked_by = "من هو أقرب منه"

    _finalize_meta(res)
    return res


def _sibs_with_gf(shares, n, alive, S, female_desc, fixed, res):
    """توزيع ما بقي للإخوة بعد الجد (مع المعادّة)."""
    fb = n["full_brother"] if alive("full_brother") else 0
    fs = n["full_sister"] if alive("full_sister") else 0
    pb = n["pat_brother"] if alive("pat_brother") else 0
    ps = n["pat_sister"] if alive("pat_sister") else 0

    def split(total, b, s, kb, ks, basis):
        u = 2 * b + s
        if u == 0:
            return
        if b:
            fixed[kb] = total * F(2 * b, u)
            shares[kb].basis = basis
        if s:
            fixed[ks] = total * F(s, u)
            shares[ks].basis = basis

    if S <= 0:
        for k in ("full_brother", "full_sister", "pat_brother", "pat_sister"):
            if alive(k):
                shares[k].blocked_by = "سقط: لم يبقَ له شيء بعد فرض الجد"
        return
    if fb or fs:
        if fb:
            split(S, fb, fs, "full_brother", "full_sister", "عصبة يقاسمون الجد")
            for k in ("pat_brother", "pat_sister"):
                if alive(k):
                    shares[k].blocked_by = "الأشقاء (بعد المعادّة)"
            return
        # شقيقات فقط
        if (pb or ps) and not female_desc:
            cap = F(1, 2) if fs == 1 else F(2, 3)
            take = min(S, cap)
            fixed["full_sister"] = take
            shares["full_sister"].basis = "تقاسم الجد ثم تستوفي فرضها بالمعادّة"
            rest = S - take
            if rest > 0:
                split(rest, pb, ps, "pat_brother", "pat_sister", "الباقي بعد استيفاء الشقيقة (المعادّة)")
            else:
                for k in ("pat_brother", "pat_sister"):
                    if alive(k):
                        shares[k].blocked_by = "الشقيقة (بعد المعادّة)"
            return
        split(S, 0, fs, "full_brother", "full_sister", "عصبة بالجد تقاسمه")
        return
    split(S, pb, ps, "pat_brother", "pat_sister", "عصبة يقاسمون الجد")


ASABA_ORDER = [
    # (المفتاح الذكر، المفتاح الأنثى المصاحبة، الوصف)
    ("son", "daughter", "عصبة بالنفس (والبنات عصبة بالغير)"),
    ("sons_son", "sons_daughter", "عصبة بالنفس (وبنات الابن عصبة بالغير)"),
    ("father", None, "عصبة بالنفس"),
    ("grandfather", None, "عصبة بالنفس"),
    ("full_brother", "full_sister", "عصبة بالنفس (والشقيقات عصبة بالغير)"),
    ("__full_sis_ghayr__", None, ""),
    ("pat_brother", "pat_sister", "عصبة بالنفس (والأخوات لأب عصبة بالغير)"),
    ("__pat_sis_ghayr__", None, ""),
    ("full_nephew", None, "عصبة بالنفس"),
    ("pat_nephew", None, "عصبة بالنفس"),
    ("full_uncle", None, "عصبة بالنفس"),
    ("pat_uncle", None, "عصبة بالنفس"),
    ("full_cousin", None, "عصبة بالنفس"),
    ("pat_cousin", None, "عصبة بالنفس"),
]


def _asaba(shares, n, alive, remainder, full_ghayr, pat_ghayr, block) -> bool:
    for male, female, basis in ASABA_ORDER:
        if male == "__full_sis_ghayr__":
            if full_ghayr and alive("full_sister"):
                shares["full_sister"].total += remainder
                _block_rest(shares, block, after="__full_sis_ghayr__", by="الأخت الشقيقة العاصبة مع الغير")
                return True
            continue
        if male == "__pat_sis_ghayr__":
            if pat_ghayr and alive("pat_sister"):
                shares["pat_sister"].total += remainder
                _block_rest(shares, block, after="__pat_sis_ghayr__", by="الأخت لأب العاصبة مع الغير")
                return True
            continue
        if not alive(male):
            continue
        fem = n[female] if female and alive(female) else 0
        u = 2 * n[male] + fem
        shares[male].total += remainder * F(2 * n[male], u)
        if shares[male].basis:
            shares[male].basis += " + الباقي تعصيباً"
        else:
            shares[male].basis = basis.split(" (")[0]
        if fem:
            # الأنثى المصاحبة صارت عصبة بالغير؛ تلغى فروضها إن وُجدت
            shares[female].total = remainder * F(fem, u)
            shares[female].basis = "عصبة بالغير للذكر مثل حظ الأنثيين"
        _block_rest(shares, block, after=male, by=HEIRS[male][0])
        return True
    return False


def _block_rest(shares, block, after, by):
    keys = [a for a, _, _ in ASABA_ORDER]
    idx = keys.index(after)
    for k in keys[idx + 1:]:
        if k.startswith("__"):
            continue
        if k in shares and shares[k].total == 0:
            block(k, by)
    # الأخوات لأب العاصبات تُحجب بعاصب أقرب
    for k in ("pat_sister",):
        if k in shares and shares[k].total == 0 and keys.index(after) < keys.index("pat_brother"):
            block(k, by)


def _finalize_meta(res: Result, keep_base=False):
    heirs = res.heirs()
    if not heirs:
        return
    if not keep_base:
        # تصح من: المقام المشترك لنصيب كل فرد
        res.final_base = lcm(*[s.each.denominator for s in heirs])
        if not res.base:
            res.base = lcm(*[s.total.denominator for s in heirs])
    # تأكد أن المجموع = 1 (أو 1 - الباقي غير الموزع)
    total = sum((s.total for s in heirs), F(0))
    assert total + res.unassigned == 1, f"sum={total}"


def format_result(res: Result, estate: float | None = None) -> str:
    """نص HTML جاهز للعرض."""
    from .ui import esc
    heirs = res.heirs()
    if not heirs:
        return "⚠️ لم تُحدَّد ورثة."
    fb = res.final_base or 1
    lines = ["⚖️ <b>قسمة التركة</b>\n"]
    for s in sorted(heirs, key=lambda x: -x.total):
        cnt = f" ×{s.count}" if s.count > 1 else ""
        sh = s.total * fb
        each = (f" — لكلٍّ {_frac(s.each)}" if s.count > 1 else "")
        line = f"• <b>{esc(s.name)}{cnt}</b>: {_frac(s.total)}{each}  <i>({int(sh)} من {fb})</i>"
        if estate:
            line += f"\n   💰 {_money(float(s.total) * estate)}" + (f" — لكلٍّ {_money(float(s.each) * estate)}" if s.count > 1 else "")
        line += f"\n   <i>{esc(s.basis)}</i>"
        lines.append(line)
    bl = res.blocked()
    if bl:
        lines.append("\n🚫 <b>لا يرثون:</b>")
        for s in bl:
            why = s.blocked_by if s.blocked_by.startswith("سقط") else "محجوب بـ" + s.blocked_by
            lines.append(f"• {esc(s.name)}{' ×' + str(s.count) if s.count > 1 else ''} — {esc(why)}")
    meta = f"📐 أصل المسألة: <b>{res.base}</b>"
    if res.awl_to:
        meta += f" — عالت إلى <b>{res.awl_to}</b>"
    if res.radd:
        meta += " — ودخلها الرد"
    meta += f" — وتصح من <b>{fb}</b>"
    lines.append("\n" + meta)
    if res.remainder_note:
        lines.append("\n⚠️ " + esc(res.remainder_note))
    for nt in res.notes:
        lines.append("\n💡 " + esc(nt))
    lines.append("\n<i>على مذهب الإمام مالك. أداة تعليمية للمراجعة — في القضايا الفعلية يُرجع إلى "
                 "المختصين والجهات الرسمية.</i>")
    return "\n".join(lines)


def _money(x: float) -> str:
    return f"{x:,.2f} دج".replace(",", " ")

# ================================================================
#  handlers/mawarith.py — حاسبة المواريث (مذهب مالك)
#  ─────────────────────────────────────────────────────────────
#  المتوفى ذكر/أنثى ← اختيار الورثة بالأزرار (+/−) موزعين على أقسام
#  ← «احسب» ← القسمة مع الأسباب والمحجوبين والأصل والعول والتصحيح،
#  وبالمبالغ إن أُدخلت قيمة التركة.
# ================================================================

from telegram import Update

from .. import inheritance as inh
from ..common import set_await, on_await
from ..ui import kb, safe_edit, send_long

GROUPS = [
    ("sp", "💍 الزوجان", ["husband", "wife"]),
    ("fu", "👶 الفروع", ["son", "daughter", "sons_son", "sons_daughter"]),
    ("us", "👴 الأصول", ["father", "mother", "grandfather", "gm_mother", "gm_father"]),
    ("ik", "👥 الإخوة", ["full_brother", "full_sister", "pat_brother", "pat_sister", "mat_brother", "mat_sister"]),
    ("as", "🧑‍🤝‍🧑 بقية العصبة", ["full_nephew", "pat_nephew", "full_uncle", "pat_uncle", "full_cousin", "pat_cousin"]),
]


def _state(context) -> dict:
    st = context.user_data.get("mw")
    if not st:
        st = context.user_data["mw"] = {"male": None, "h": {}, "estate": None}
    return st


def _summary(st) -> str:
    h = {k: v for k, v in st["h"].items() if v}
    if not h:
        return "<i>لم تُختر ورثة بعد.</i>"
    return "، ".join(f"{inh.HEIRS[k][0]}{' ×' + str(v) if v > 1 else ''}" for k, v in h.items())


def _group_kb(st, gid):
    g = next(x for x in GROUPS if x[0] == gid)
    rows = []
    for k in g[2]:
        if k == "husband" and st["male"]:
            continue
        if k == "wife" and st["male"] is False:
            continue
        name, mx = inh.HEIRS[k]
        c = st["h"].get(k, 0)
        if mx == 1:
            rows.append([(("✅ " if c else "⬜ ") + name, f"MW:t:{gid}:{k}")])
        else:
            rows.append([(f"{name}: {c}", "noop"), ("➕", f"MW:+:{gid}:{k}"), ("➖", f"MW:-:{gid}:{k}")])
    tabs = [((("• " + " ".join(label.split()[1:]) + " •") if x == gid else " ".join(label.split()[1:])), f"MW:g:{x}")
            for x, label, _ in GROUPS]
    rows.append(tabs[:3])
    rows.append(tabs[3:])
    rows.append([("✅ احسب", "MW:calc"), ("💰 قيمة التركة", "MW:amt")])
    rows.append([("🔄 مسألة جديدة", "MW:new"), ("🏠 الرئيسية", "home")])
    return kb(*rows)


def _group_text(st, gid):
    g = next(x for x in GROUPS if x[0] == gid)
    est = f"\n💰 التركة: {inh._money(st['estate'])}" if st.get("estate") else ""
    return (f"⚖️ <b>حاسبة المواريث</b> — المتوفى: <b>{'ذكر' if st['male'] else 'أنثى'}</b>{est}\n\n"
            f"<b>الورثة:</b> {_summary(st)}\n\n{g[1]} — اختر من الأقسام ثم اضغط «احسب»:")


async def route(update: Update, context, args):
    q = update.callback_query
    sub = args[0] if args else "start"
    st = _state(context)

    if sub in ("start", "new"):
        context.user_data["mw"] = {"male": None, "h": {}, "estate": None}
        return await safe_edit(q.message,
                               "⚖️ <b>حاسبة المواريث</b> — على مذهب الإمام مالك\n\n"
                               "تحسب الفروض والتعصيب والحجب والعول والرد، والمسائل الملقّبة "
                               "(العمريتان، المشرّكة، الأكدرية، الجد مع الإخوة والمعادّة).\n\n"
                               "<b>المتوفى:</b>",
                               kb([("👨 ذكر", "MW:m:1"), ("👩 أنثى", "MW:m:0")], [("🏠 الرئيسية", "home")]))
    if sub == "m":
        st["male"] = args[1] == "1"
        st["h"].pop("husband" if st["male"] else "wife", None)
        return await safe_edit(q.message, _group_text(st, "sp"), _group_kb(st, "sp"))
    if st["male"] is None:
        return await route(update, context, ["start"])

    if sub == "g":
        return await safe_edit(q.message, _group_text(st, args[1]), _group_kb(st, args[1]))
    if sub in ("+", "-", "t"):
        gid, k = args[1], args[2]
        if k not in inh.HEIRS:
            return
        mx = inh.HEIRS[k][1]
        c = st["h"].get(k, 0)
        if sub == "+":
            c = min(mx, c + 1)
        elif sub == "-":
            c = max(0, c - 1)
        else:
            c = 0 if c else 1
        st["h"][k] = c
        return await safe_edit(q.message, _group_text(st, gid), _group_kb(st, gid))
    if sub == "amt":
        set_await(context, "mw_amount")
        return await safe_edit(q.message, "💰 اكتب قيمة التركة بالدينار (أرقام فقط)، أو 0 لإلغائها:",
                               kb([("⬅️ رجوع", "MW:g:sp")]))
    if sub == "calc":
        h = {k: v for k, v in st["h"].items() if v}
        if not h:
            return await q.answer("اختر الورثة أولاً.", show_alert=True)
        res = inh.compute(h, st["male"])
        text = f"<b>الورثة:</b> {_summary(st)}\n\n" + inh.format_result(res, st.get("estate"))
        try:
            await q.message.delete()
        except Exception:
            pass
        await send_long(context.bot, update.effective_chat.id, text, reply_markup=kb(
            [("✏️ تعديل الورثة", "MW:g:sp"), ("🔄 مسألة جديدة", "MW:new")],
            [("🏠 الرئيسية", "home")]))


@on_await("mw_amount")
async def amount_input(update: Update, context, state):
    t = update.message.text.replace(" ", "").replace(",", "").replace("٬", "")
    t = t.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    try:
        v = float(t)
        if v < 0:
            raise ValueError
    except ValueError:
        set_await(context, "mw_amount")
        return await update.message.reply_text("⚠️ اكتب رقماً صحيحاً، مثل 1500000")
    st = _state(context)
    st["estate"] = v or None
    await update.message.reply_text(_group_text(st, "sp"), reply_markup=_group_kb(st, "sp"))


ROUTES = {"MW": route}

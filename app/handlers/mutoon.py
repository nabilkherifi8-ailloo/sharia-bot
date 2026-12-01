# ================================================================
#  handlers/mutoon.py — حفظ المتون والتسميع
#  ─────────────────────────────────────────────────────────────
#  📖 الحفظ: مقاطع قصيرة (5 أبيات أو 3 جمل) مع العنوان والترقيم.
#  🎯 التسميع الذاتي: تلميح بأول الكلمات ← تسمّع من حفظك ← «أظهر»
#     ← تقيّم نفسك (حفظته / أعده). ما تخطئ فيه يعود في المراجعة.
#  ✍️ التسميع الكتابي: يُعرض صدر البيت فتكتب عجزه (أو أول الجملة
#     فتكمل)، ويصحّح البوت بتجاهل التشكيل والهمزات.
# ================================================================

import random

from telegram import Update

from .. import mutoon
from ..common import set_await, on_await
from ..ui import esc, kb, pager_row, progress_bar, safe_edit

CHUNK_NAZM, CHUNK_NATHR = 5, 3


def _fmt_unit(m, i, show_num=True) -> str:
    num = f"<b>{i + 1}.</b> " if show_num else ""
    if m.is_nazm:
        a, b = m.halves(i)
        if b:
            return f"{num}{esc(a)}\n          {esc(b)}"
    return f"{num}{esc(m.units[i])}"


def _chunk(m):
    return CHUNK_NAZM if m.is_nazm else CHUNK_NATHR


async def route(update: Update, context, args):
    q = update.callback_query
    uid = update.effective_user.id
    sub = args[0] if args else "0"

    if sub.isdigit():
        return await _list(q, uid, int(sub))
    mid = args[1] if len(args) > 1 else ""
    m = await mutoon.get(mid)
    if not m:
        return await safe_edit(q.message, "⚠️ هذا المتن لم يعد موجوداً.", kb([("🧾 المتون", "MT:0")]))

    if sub == "o":
        return await _open(q, uid, m)
    if sub == "l":
        return await _learn(q, uid, m, int(args[2]))
    if sub == "s":
        return await _sections(q, m, int(args[2]) if len(args) > 2 else 0)
    if sub == "q":   # تسميع ذاتي: MT:q:<mid>:<i|r>:<j>:<0|1>
        return await _self_check(q, uid, m, args[2], int(args[3]), args[4] == "1")
    if sub == "g":   # تقييم: MT:g:<mid>:<i|r>:<j>:<1|0>
        return await _grade(q, uid, m, args[2], int(args[3]), args[4] == "1")
    if sub == "t":
        return await _review_next(q, uid, m)
    if sub == "w":
        return await _write_start(q, context, uid, m)
    if sub == "rz":
        return await safe_edit(q.message, f"🔄 حذف تقدّمك في «{esc(m.title)}» والبدء من جديد؟",
                               kb([("✅ نعم", f"MT:rzok:{m.id}"), ("❌ لا", f"MT:o:{m.id}")]))
    if sub == "rzok":
        await mutoon.reset_progress(uid, m.id)
        await q.answer("✅ بدأت من جديد")
        return await _open(q, uid, m)


async def _list(q, uid, page):
    ms = await mutoon.all_matns()
    prog = await mutoon.all_progress(uid)
    rows = []
    for m in ms[page * 10:(page + 1) * 10]:
        done = len(prog.get(m.id, {}).get("m", []))
        mark = " ✅" if done and done == len(m.units) else ""
        rows.append([(f"{'📜' if m.is_nazm else '📄'} {m.title[:32]} — {done}/{len(m.units)}{mark}", f"MT:o:{m.id}")])
    rows.append(pager_row("MT:", page, len(ms), 10))
    rows.append([("🏠 الرئيسية", "home")])
    await safe_edit(q.message,
                    "🧾 <b>حفظ المتون</b>\n\nاختر المتن. تحفظ مقطعاً مقطعاً، ثم تسمّع لنفسك أو كتابةً، "
                    "ويتابع البوت ما أتقنته وما يحتاج مراجعة.", kb(*rows))


async def _open(q, uid, m):
    p = await mutoon.progress(uid, m.id)
    total = len(m.units)
    done = len(p["m"])
    pct = round(done * 100 / total) if total else 0
    unit = "بيتاً" if m.is_nazm else "جملة"
    lines = [f"{'📜' if m.is_nazm else '📄'} <b>{esc(m.title)}</b>"]
    if m.author:
        lines.append(f"✍️ {esc(m.author)}")
    if m.subject:
        lines.append(f"📚 {esc(m.subject)} · {total} {unit}")
    lines.append(f"\n{progress_bar(pct)} {pct}%\n✅ أتقنت: <b>{done}</b>  ·  🔁 للمراجعة: <b>{len(p['r'])}</b>")
    if m.note:
        lines.append(f"\n<i>ℹ️ {esc(m.note)}</i>")
    if m.source:
        lines.append(f"\n<i>المصدر: {esc(m.source.split(' (')[0])}</i>")
    pos = min(p["pos"], max(0, total - 1))
    rows = [[(f"📖 تابع الحفظ (من {pos + 1})" if pos else "📖 ابدأ الحفظ", f"MT:l:{m.id}:{pos}")]]
    if done or p["r"]:
        rows.append([("🎯 سمّع لنفسك", f"MT:t:{m.id}"), ("✍️ تسميع كتابي", f"MT:w:{m.id}")])
    if m.sections:
        rows.append([("📑 الأبواب", f"MT:s:{m.id}:0")])
    rows.append([("🔄 من جديد", f"MT:rz:{m.id}"), ("⬅️ المتون", "MT:0")])
    await safe_edit(q.message, "\n".join(lines), kb(*rows))


async def _sections(q, m, page):
    size = 12
    rows = [[(f"{t[:40]} ({start + 1})", f"MT:l:{m.id}:{start}")]
            for t, start in m.sections[page * size:(page + 1) * size]]
    rows.append(pager_row(f"MT:s:{m.id}:", page, len(m.sections), size))
    rows.append([("⬅️ رجوع", f"MT:o:{m.id}")])
    await safe_edit(q.message, f"📑 <b>أبواب {esc(m.title)}</b>", kb(*rows))


async def _learn(q, uid, m, i):
    total = len(m.units)
    i = max(0, min(i, total - 1))
    end = min(total, i + _chunk(m))
    sec = m.section_of(i)
    lines = [f"📖 <b>{esc(m.title)}</b> — {i + 1}–{end} من {total}"]
    if sec:
        lines.append(f"<b>❖ {esc(sec)}</b>")
    lines.append("")
    for j in range(i, end):
        for t, start in m.sections:
            if start == j and j != i:
                lines.append(f"\n<b>❖ {esc(t)}</b>")
        lines.append(_fmt_unit(m, j))
    lines.append("\n<i>كرّر المقطع حتى تحفظه، ثم اضغط «سمّع هذا المقطع».</i>")
    p = await mutoon.progress(uid, m.id)
    if p["pos"] < i:
        p["pos"] = i
        await mutoon.save_progress(uid, m.id, p)
    nav = []
    if i > 0:
        nav.append(("◀️ السابق", f"MT:l:{m.id}:{max(0, i - _chunk(m))}"))
    if end < total:
        nav.append(("التالي ▶️", f"MT:l:{m.id}:{end}"))
    await safe_edit(q.message, "\n".join(lines), kb(
        [("🎯 سمّع هذا المقطع", f"MT:q:{m.id}:{i}:{i}:0")],
        nav, [("📜 المتن", f"MT:o:{m.id}"), ("🏠 الرئيسية", "home")]))


async def _self_check(q, uid, m, block, j, revealed):
    """block = رقم بداية المقطع، أو r في وضع المراجعة."""
    if not 0 <= j < len(m.units):
        return await _open(q, uid, m)
    head = (f"🎯 <b>تسميع</b> — {esc(m.title)}\n" +
            (f"المقطع {int(block) + 1}–{min(len(m.units), int(block) + _chunk(m))} · البيت/الجملة {j + 1}"
             if block != "r" else f"مراجعة · رقم {j + 1}"))
    sec = m.section_of(j)
    if sec:
        head += f"\n<i>❖ {esc(sec)}</i>"
    if not revealed:
        text = f"{head}\n\n💡 <b>{esc(mutoon.cue(m, j))}</b>\n\n<i>سمّعه من حفظك (بصوت أو في نفسك) ثم اضغط «أظهر».</i>"
        return await safe_edit(q.message, text, kb(
            [("👁️ أظهر", f"MT:q:{m.id}:{block}:{j}:1")],
            [("✖️ إنهاء", f"MT:o:{m.id}")]))
    text = f"{head}\n\n{_fmt_unit(m, j)}\n\n<b>هل سمّعته صحيحاً؟</b>"
    await safe_edit(q.message, text, kb(
        [("✅ حفظته", f"MT:g:{m.id}:{block}:{j}:1"), ("🔁 أحتاج مراجعة", f"MT:g:{m.id}:{block}:{j}:0")],
        [("✖️ إنهاء", f"MT:o:{m.id}")]))


async def _grade(q, uid, m, block, j, ok):
    await mutoon.grade(uid, m.id, j, ok)
    if block == "r":
        return await _review_next(q, uid, m, last=j)
    start = int(block)
    end = min(len(m.units), start + _chunk(m))
    if j + 1 < end:
        return await _self_check(q, uid, m, block, j + 1, False)
    p = await mutoon.progress(uid, m.id)
    got = sum(1 for x in range(start, end) if x in p["m"])
    if end > p["pos"] and got == end - start:
        p["pos"] = end if end < len(m.units) else p["pos"]
        await mutoon.save_progress(uid, m.id, p)
    msg = (f"🎉 <b>أتقنت المقطع كاملاً ({got}/{end - start})</b>" if got == end - start else
           f"📊 أتقنت <b>{got}</b> من {end - start} — أعد المقطع لتثبيت الباقي.")
    rows = []
    if got == end - start and end < len(m.units):
        rows.append([("▶️ المقطع التالي", f"MT:l:{m.id}:{end}")])
    rows.append([("🔁 أعد المقطع", f"MT:l:{m.id}:{start}")])
    rows.append([("📜 المتن", f"MT:o:{m.id}")])
    await safe_edit(q.message, msg, kb(*rows))


async def _review_next(q, uid, m, last=None):
    p = await mutoon.progress(uid, m.id)
    pool = [i for i in p["r"] if i != last] or [i for i in p["m"] if i != last] or p["r"] or p["m"]
    if not pool:
        return await safe_edit(q.message, "لم تحفظ شيئاً بعد في هذا المتن — ابدأ بالحفظ أولاً.",
                               kb([("📖 ابدأ الحفظ", f"MT:l:{m.id}:0")], [("📜 المتن", f"MT:o:{m.id}")]))
    # الأولوية لما يحتاج مراجعة
    j = random.choice([i for i in p["r"] if i != last] or pool)
    await _self_check(q, uid, m, "r", j, False)


# ────────────────────────────────────────────────────────────────
#  التسميع الكتابي
# ────────────────────────────────────────────────────────────────

async def _write_start(q, context, uid, m, msg=None):
    p = await mutoon.progress(uid, m.id)
    pool = p["r"] or p["m"]
    if not pool:
        return await safe_edit(q.message, "احفظ مقطعاً أولاً ثم جرّب التسميع الكتابي.",
                               kb([("📖 ابدأ الحفظ", f"MT:l:{m.id}:0")]))
    j = random.choice(pool)
    shown, _ = mutoon.prompt_and_answer(m, j)
    set_await(context, "mt_write", mid=m.id, j=j)
    what = "اكتب عجز البيت" if m.is_nazm and m.halves(j)[1] else "أكمل الجملة"
    text = (f"✍️ <b>تسميع كتابي</b> — {esc(m.title)} · رقم {j + 1}\n\n"
            f"<b>{esc(shown)}</b> …\n\n{what} (لا يلزم التشكيل):")
    if q:
        await safe_edit(q.message, text, kb([("👁️ أظهر الجواب", f"MT:q:{m.id}:r:{j}:1")],
                                             [("✖️ إنهاء", f"MT:o:{m.id}")]))
    else:
        await msg.reply_text(text, reply_markup=kb([("👁️ أظهر الجواب", f"MT:q:{m.id}:r:{j}:1")],
                                                   [("✖️ إنهاء", f"MT:o:{m.id}")]))


@on_await("mt_write")
async def write_input(update: Update, context, state):
    m = await mutoon.get(state["mid"])
    if not m:
        return
    j = state["j"]
    _, expected = mutoon.prompt_and_answer(m, j)
    score = mutoon.similarity(expected, update.message.text)
    if score >= 0.85:
        verdict = "✅ <b>أحسنت! صحيح.</b>"
        ok = True
    elif score >= 0.6:
        miss = mutoon.diff_hint(expected, update.message.text)
        verdict = "🟡 <b>قريب جداً</b>" + (f" — راجع: {esc(miss)}" if miss else "")
        ok = False
    else:
        verdict = "❌ <b>يحتاج مراجعة.</b>"
        ok = False
    await mutoon.grade(update.effective_user.id, m.id, j, ok)
    await update.message.reply_text(
        f"{verdict}\n\n{_fmt_unit(m, j)}\n\n<i>نسبة المطابقة: {round(score * 100)}%</i>",
        reply_markup=kb([("✍️ سؤال آخر", f"MT:w:{m.id}"), ("🎯 تسميع ذاتي", f"MT:t:{m.id}")],
                        [("📜 المتن", f"MT:o:{m.id}")]))


ROUTES = {"MT": route}

# ================================================================
#  handlers/quiz.py — الاختبارات، المراجعة الذكية، لوحات المتصدرين
# ================================================================

import random
import secrets

from telegram import Update

from .. import content, users, catalog
from ..ui import esc, kb, pager_row, safe_edit

MEDALS = ["🥇", "🥈", "🥉"]


def _year_of_subj(subj_id):
    y = catalog.ancestor_of_kind(subj_id, "year") if subj_id else None
    return y["id"] if y else None


def _scope_filter(scope: str, year_id: str | None):
    """scope: y = سنتي (+ الأسئلة العامة)، a = الكل، s<nid> = مادة."""
    if scope.startswith("s"):
        nid = scope[1:]
        return lambda q: q.get("subj") == nid
    if scope == "y" and year_id:
        return lambda q: not q.get("subj") or _year_of_subj(q["subj"]) == year_id
    return None


def _scope_title(scope: str) -> str:
    if scope.startswith("s"):
        n = catalog.node(scope[1:])
        return f"📚 {n['name']}" if n else "📚 مادة"
    return {"y": "🎓 أسئلة سنتي", "a": "🎲 أسئلة متنوعة", "r": "🔁 مراجعة أخطائي"}.get(scope, "📝 اختبار")


# ────────────────────────────────────────────────────────────────
#  القائمة
# ────────────────────────────────────────────────────────────────

async def menu_view(uid: int):
    await catalog.load()
    prof = await users.profile(uid)
    year_id = prof.get("year") if catalog.node(prof.get("year")) else None
    pts = await users.points_of(uid)
    wpts = await users.weekly_points(uid)
    streak = users.current_streak(prof)
    due, total_rev = await users.review_counts(uid)
    q_total = int(prof.get("q_total") or 0)
    q_right = int(prof.get("q_right") or 0)
    acc = f"{round(q_right * 100 / q_total)}%" if q_total else "—"

    lines = ["📝 <b>الاختبارات</b>\n",
             f"⭐ نقاطك: <b>{pts}</b>  ·  هذا الأسبوع: <b>{wpts}</b>",
             f"🔥 أيام متتالية: <b>{streak}</b>  ·  🎯 الدقة: <b>{acc}</b>"]
    if total_rev:
        lines.append(f"🔁 في المراجعة: <b>{total_rev}</b>" + (f" — <b>{due}</b> مستحقة الآن" if due else ""))
    if streak == 0 and prof.get("streak_best"):
        lines.append("<i>أجب عن سؤال اليوم لتبدأ سلسلة جديدة 🔥</i>")

    rows = []
    rows.append([("🎓 سؤال من سنتي", "Q:go:y")] if year_id else [("🎲 سؤال عشوائي", "Q:go:a")])
    rows.append([("📚 اختبار في مادة", "Q:subj:0")])
    if total_rev:
        rows.append([(f"🔁 راجع أخطائي ({due})" if due else "🔁 أخطائي (لا شيء مستحق الآن)", "Q:go:r")])
    if total_rev >= 2:
        rows.append([("🧠 حلّل أخطائي بالمساعد الذكي", "X:an")])
    rows.append([("🏆 الترتيب", "P:board:w"), ("🏠 الرئيسية", "home")])
    return "\n".join(lines), kb(*rows)


async def _ask(q, context, uid, scope):
    """يعرض سؤالاً جديداً ضمن النطاق."""
    ud = context.user_data
    await catalog.load()
    prof = await users.profile(uid)
    year_id = prof.get("year") if catalog.node(prof.get("year")) else None
    item = None

    if scope == "r":
        due = await users.review_due(uid, 30)
        random.shuffle(due)
        for qid in due:
            item = await content.quiz_get(qid)
            if item:
                break
            await users.review_forget(uid, qid)  # سؤال حُذف من البنك
        if not item:
            _, total = await users.review_counts(uid)
            msg = ("🎉 <b>أحسنت! لا أسئلة مستحقة للمراجعة الآن.</b>\n\n"
                   + (f"لديك {total} سؤالاً ستعود إليك في موعدها." if total else "أتقنت كل أخطائك السابقة 🌟"))
            return await safe_edit(q.message, msg, kb([("📝 الاختبارات", "Q:menu")], [("🏠 الرئيسية", "home")]))
    else:
        recent = ud.get("quiz_recent", [])
        item = await content.quiz_random(exclude=recent, pool_filter=_scope_filter(scope, year_id))
        if not item and scope == "y":
            item = await content.quiz_random(exclude=recent)
        if not item:
            return await safe_edit(q.message, "📭 لا توجد أسئلة في هذا القسم بعد.",
                                   kb([("📝 الاختبارات", "Q:menu")], [("🏠 الرئيسية", "home")]))
        ud["quiz_recent"] = (recent + [item["id"]])[-15:]

    tok = secrets.token_hex(3)
    ud["quiz_open"] = {"id": item["id"], "tok": tok, "scope": scope}
    order = list(range(len(item["choices"])))
    random.shuffle(order)
    rows = [[(item["choices"][i], f"Q:a:{item['id']}:{i}:{tok}")] for i in order]
    rows.append([("⏭️ تخطّ", f"Q:go:{scope}"), ("📝 القائمة", "Q:menu")])
    pts = 1 if scope == "r" else item.get("points", 1)
    subj = catalog.node(item.get("subj"))
    tag = f"\n<i>📚 {esc(subj['name'])}</i>" if subj and not scope.startswith("s") else ""
    await safe_edit(q.message, f"{_scope_title(scope)}  ·  ⭐ {pts}{tag}\n\n❓ <b>{esc(item['q'])}</b>", kb(*rows))


async def quiz(update: Update, context, args):
    q = update.callback_query
    uid = update.effective_user.id
    sub = args[0] if args else "menu"
    ud = context.user_data

    if sub == "menu":
        t, k = await menu_view(uid)
        return await safe_edit(q.message, t, k)

    if sub == "start":  # توافق مع الأزرار القديمة
        prof = await users.profile(uid)
        return await _ask(q, context, uid, "y" if prof.get("year") else "a")

    if sub == "go":
        return await _ask(q, context, uid, args[1] if len(args) > 1 else "a")

    if sub == "subj":
        return await _subjects_view(q, uid, int(args[1]) if len(args) > 1 and args[1].isdigit() else 0)

    if sub == "a":
        qid, choice, tok = int(args[1]), int(args[2]), args[3]
        opened = ud.get("quiz_open")
        if not opened or opened["id"] != qid or opened["tok"] != tok:
            return await q.answer("⏳ انتهت صلاحية هذا السؤال — خذ سؤالاً جديداً.", show_alert=True)
        ud.pop("quiz_open", None)
        scope = opened.get("scope", "a")
        item = await content.quiz_get(qid)
        if not item:
            return await q.answer("⚠️ حُذف هذا السؤال.", show_alert=True)
        right = choice == item["answer"]
        pts = (1 if scope == "r" else int(item.get("points", 1))) if right else 0

        rev_note = ""
        if right:
            r = await users.review_right(uid, qid)
            if r == "done":
                rev_note = "\n🌟 أتقنت هذا السؤال — خرج من المراجعة."
            elif r == "next":
                rev_note = "\n🔁 سيعود إليك لاحقاً للتثبيت."
        else:
            await users.review_wrong(uid, qid)
            rev_note = "\n🔁 أُضيف إلى «مراجعة أخطائي» — سيعود إليك غداً."

        res = await users.record_answer(uid, right, pts)
        result = (f"✅ <b>إجابة صحيحة!</b> +{pts} نقطة" if right
                  else f"❌ <b>خاطئة.</b>\nالصحيح: <b>{esc(item['choices'][item['answer']])}</b>")
        text = f"❓ {esc(item['q'])}\n\n{result}"
        if item.get("explain"):
            text += f"\n\n💡 {esc(item['explain'])}"
        text += rev_note
        text += f"\n\n⭐ نقاطك: <b>{res['total']}</b>"
        if res["streak_up"] and res["streak"] > 1:
            text += f"\n🔥 <b>{res['streak']} أيام متتالية!</b> واصل غداً."
        elif res["streak_up"]:
            text += "\n🔥 بدأت سلسلة جديدة — عُد غداً لتستمر."
        if res["new_badges"]:
            text += "\n\n🎉 <b>إنجاز جديد:</b> " + " ".join(res["new_badges"])
        await q.answer("✅ صحيح!" if right else "❌ خطأ")
        return await safe_edit(q.message, text, kb(
            [("➡️ السؤال التالي", f"Q:go:{scope}")],
            [("📝 القائمة", "Q:menu"), ("🏆 الترتيب", "P:board:w")],
            [("🏠 الرئيسية", "home")]))


async def _subjects_view(q, uid, page):
    await catalog.load()
    counts = await content.quiz_count_by_subj()
    prof = await users.profile(uid)
    year_id = prof.get("year")
    subs = [catalog.node(s) for s in counts if catalog.node(s)]
    # مواد سنة الطالب أولاً
    subs.sort(key=lambda n: (_year_of_subj(n["id"]) != year_id, catalog.path_text(n["id"])))
    size = 12
    rows = [[(f"{n['name']} · {counts[n['id']]} ❓", f"Q:go:s{n['id']}")] for n in subs[page * size:(page + 1) * size]]
    rows.append(pager_row("Q:subj:", page, len(subs), size))
    rows.append([("⬅️ رجوع", "Q:menu"), ("🏠 الرئيسية", "home")])
    text = ("📚 <b>اختر المادة:</b>" if subs else
            "📭 لم تُربط أسئلة بالمواد بعد.\nجرّب «سؤال من سنتي» أو «سؤال عشوائي».")
    await safe_edit(q.message, text, kb(*rows))


# ────────────────────────────────────────────────────────────────
#  لوحات المتصدرين: الأسبوع / الكل / سنتي
# ────────────────────────────────────────────────────────────────

async def board(update: Update, context, args):
    q = update.callback_query
    uid = update.effective_user.id
    scope = args[1] if len(args) > 1 else "w"   # P:board:<w|a|y>
    await catalog.load()
    prof = await users.profile(uid)
    year_id = prof.get("year") if catalog.node(prof.get("year")) else None

    if scope == "w":
        top = await users.weekly_board(10)
        mine = await users.weekly_points(uid)
        title = "🏆 <b>تحدي هذا الأسبوع</b>\n<i>يبدأ كل أحد — النتائج تُعلن السبت مساءً</i>"
    elif scope == "y" and year_id:
        allp = await users.leaderboard(300)
        profs = await users.profiles_bulk([u for u, _ in allp])
        top = [(u, s) for u, s in allp if profs.get(int(u), {}).get("year") == year_id][:10]
        mine = await users.points_of(uid)
        title = f"🏆 <b>متصدرو {esc(catalog.node(year_id)['name'])}</b>"
    else:
        scope = "a"
        top = await users.leaderboard(10)
        mine = await users.points_of(uid)
        title = "🏆 <b>المتصدرون — كل الأوقات</b>"

    profs = await users.profiles_bulk([u for u, _ in top])
    lines = [title, ""]
    if not top:
        lines.append("لا أحد بعد — كن الأول! 📝")
    for i, (u, s) in enumerate(top):
        p = profs.get(int(u), {})
        name = users.display_name(p, "طالب")
        name = name[:18] + "…" if len(name) > 18 else name
        st = users.current_streak(p)
        fire = f" 🔥{st}" if st >= 3 else ""
        me = " ⬅️ أنت" if int(u) == uid else ""
        lines.append(f"{MEDALS[i] if i < 3 else f'{i + 1}.'} {esc(name)} — <b>{int(s)}</b>{fire}{me}")
    lines.append(f"\n⭐ نقاطك هنا: <b>{mine}</b>")

    def tab(code, label):
        return (("• " + label + " •") if code == scope else label, f"P:board:{code}")
    tabs = [tab("w", "الأسبوع"), tab("a", "الكل")]
    if year_id:
        tabs.append(tab("y", "سنتي"))
    await safe_edit(q.message, "\n".join(lines), kb(
        tabs, [("📝 اختبار", "Q:menu"), ("🏠 الرئيسية", "home")]))


ROUTES = {"Q": quiz, "P": board}

# ================================================================
#  handlers/quiz.py — الاختبار القصير ولوحة المتصدرين
# ================================================================

import random
import secrets

from telegram import Update

from .. import content, users
from ..ui import esc, kb, safe_edit

MEDALS = ["🥇", "🥈", "🥉"]


async def quiz(update: Update, context, args):
    q = update.callback_query
    sub = args[0] if args else "start"
    ud = context.user_data

    if sub == "start":
        recent = ud.get("quiz_recent", [])
        item = await content.quiz_random(exclude=recent)
        if not item:
            return await safe_edit(q.message, "⚠️ بنك الأسئلة فارغ حالياً.", kb([("🏠 الرئيسية", "home")]))
        ud["quiz_recent"] = (recent + [item["id"]])[-15:]
        tok = secrets.token_hex(3)
        ud["quiz_open"] = {"id": item["id"], "tok": tok}
        order = list(range(len(item["choices"])))
        random.shuffle(order)
        rows = [[(item["choices"][i], f"Q:a:{item['id']}:{i}:{tok}")] for i in order]
        rows.append([("⏭️ تخطّ", "Q:start"), ("🏠 الرئيسية", "home")])
        return await safe_edit(q.message, f"📝 <b>اختبار قصير</b>  ·  ⭐ {item.get('points', 1)} نقطة\n\n{esc(item['q'])}",
                               kb(*rows))

    if sub == "a":
        qid, choice, tok = int(args[1]), int(args[2]), args[3]
        opened = ud.get("quiz_open")
        if not opened or opened["id"] != qid or opened["tok"] != tok:
            return await q.answer("⏳ انتهت صلاحية هذا السؤال — خذ سؤالاً جديداً.", show_alert=True)
        ud.pop("quiz_open", None)
        item = await content.quiz_get(qid)
        if not item:
            return await q.answer("⚠️ حُذف هذا السؤال.", show_alert=True)
        uid = update.effective_user.id
        right = choice == item["answer"]
        pts = int(item.get("points", 1))
        if right:
            total, new_badges = await users.add_points(uid, pts)
            result = f"✅ <b>إجابة صحيحة!</b> +{pts} نقطة"
        else:
            total, new_badges = await users.points_of(uid), []
            result = f"❌ <b>خاطئة.</b>\nالصحيح: <b>{esc(item['choices'][item['answer']])}</b>"
        streak = ud.get("quiz_streak", 0) + 1 if right else 0
        ud["quiz_streak"] = streak
        text = f"📝 {esc(item['q'])}\n\n{result}"
        if item.get("explain"):
            text += f"\n\n💡 {esc(item['explain'])}"
        text += f"\n\n⭐ نقاطك: <b>{total}</b>"
        if streak >= 3:
            text += f"  ·  🔥 {streak} صحيحة متتالية"
        if new_badges:
            text += "\n\n🎉 <b>إنجاز جديد:</b> " + " ".join(new_badges)
        await q.answer("✅ صحيح!" if right else "❌ خطأ")
        return await safe_edit(q.message, text, kb(
            [("🔁 سؤال جديد", "Q:start")],
            [("🏆 الترتيب", "P:board"), ("🏠 الرئيسية", "home")]))


async def board(update: Update, context, args):
    q = update.callback_query
    uid = update.effective_user.id
    top = await users.leaderboard(10)
    profs = await users.profiles_bulk([u for u, _ in top])
    lines = ["🏆 <b>لوحة المتصدرين</b>\n"]
    if not top:
        lines.append("لا أحد بعد — كن الأول! 📝")
    for i, (u, s) in enumerate(top):
        name = users.display_name(profs.get(int(u), {}), "طالب")
        if len(name) > 18:
            name = name[:18] + "…"
        me = " ⬅️ أنت" if int(u) == uid else ""
        lines.append(f"{MEDALS[i] if i < 3 else f'{i + 1}.'} {esc(name)} — <b>{int(s)}</b>{me}")
    rank = await users.rank_of(uid)
    pts = await users.points_of(uid)
    lines.append(f"\n⭐ نقاطك: <b>{pts}</b>" + (f"  ·  ترتيبك: <b>{rank}</b>" if rank else ""))
    await safe_edit(q.message, "\n".join(lines), kb(
        [("📝 اختبار قصير", "Q:start")], [("🏠 الرئيسية", "home")]))


ROUTES = {"Q": quiz, "P": board}

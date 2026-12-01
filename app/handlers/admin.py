# ================================================================
#  handlers/admin.py — لوحة المشرفين (/admin) — كل شيء بالأزرار
# ================================================================

import os
import json
import asyncio
import logging
from datetime import datetime

from telegram import Update
from telegram.error import Forbidden, BadRequest, RetryAfter
from telegram.ext import ContextTypes

from .. import catalog, users, content, config, backup
from ..storage import store
from ..catalog import CATS, CAT_ICON, KIND_LABEL, KINDS
from ..common import is_admin, is_owner, role_of, set_await, clear_await, on_await
from ..ui import esc, kb, pairs, pager_row, safe_edit, progress_bar

log = logging.getLogger(__name__)


def _who(update: Update) -> str:
    return update.effective_user.full_name or str(update.effective_user.id)


async def _audit(update, action):
    await content.audit(update.effective_user.id, _who(update), action)


# ════════════════════════════════════════════════════════════════
#  الدخول
# ════════════════════════════════════════════════════════════════

def main_menu_kb(role: str, open_tickets: int = 0):
    if role is True:
        role = "owner"
    elif role is False:
        role = "admin"
    if role == "content":
        return kb(
            [("📚 إدارة الدروس", "A:n:root"), ("📝 الكويز", "A:q:0")],
            [("📅 جداول المحاضرات", "A:tt"), ("📚 القاموس", "A:t:0")],
            [("🗓️ التقويم والامتحانات", "A:c")],
            [("✖️ إغلاق", "A:x")])
    rows = [
        [("📚 إدارة الدروس", "A:n:root"), ("📝 الكويز", "A:q:0")],
        [(f"📩 رسائل الطلاب المفتوحة ({open_tickets})", "A:tk")],
        [("📢 إعلان للطلاب", "A:b"), ("🗳️ استطلاع", "A:p")],
        [("🗓️ التقويم والامتحانات", "A:c"), ("📚 القاموس", "A:t:0")],
        [("📅 جداول المحاضرات", "A:tt"), ("❓ الأسئلة الشائعة", "A:fq:0")],
        [("💬 الردود الجاهزة", "A:cr"), ("📊 الإحصائيات", "A:s")],
        [("🗑️ سلة المحذوفات", "A:tr"), ("📜 سجل العمليات", "A:log")],
    ]
    if role == "owner":
        rows.append([("💾 نسخة احتياطية", "A:bk"), ("👥 المشرفون والأدوار", "A:ad")])
    rows.append([("✖️ إغلاق", "A:x")])
    return kb(*rows)


async def _menu(uid, bot):
    role = await role_of(uid, bot)
    n = len(await content.tickets_open(100)) if role != "content" else 0
    text = MAIN_TEXT + (f"\n\n<i>دورك: {users.ROLES.get(role, '👑 المالك')}</i>" if role != "owner" else "")
    return text, main_menu_kb(role, n)


MAIN_TEXT = ("🛠️ <b>لوحة المشرفين</b>\n\n"
             "كل الإدارة هنا بالأزرار.\n"
             "📥 <b>لرفع دروس:</b> إدارة الدروس ← اختر المادة ← «رفع دروس هنا» ثم أرسل الملفات دفعة واحدة.")


async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not await is_admin(uid, context.bot):
        return
    if update.effective_chat.type != "private":
        return await update.message.reply_text("🛠️ افتح اللوحة في الخاص: أرسل /admin للبوت مباشرة.")
    clear_await(context)
    context.user_data.pop("upl", None)
    await catalog.load()
    text, markup = await _menu(uid, context.bot)
    await update.message.reply_text(text, reply_markup=markup)


async def cmd_adminhelp(update: Update, context):
    if not await is_admin(update.effective_user.id, context.bot):
        return
    await update.message.reply_text(
        "🛠️ <b>دليل المشرف</b>\n\n"
        "• /admin — لوحة الإدارة الكاملة (في الخاص)\n"
        "• /stats — إحصائيات سريعة (في المجموعة أو الخاص)\n"
        "• للرد على طالب: Reply على رسالته في مجموعة المشرفين\n\n"
        "<b>رفع الدروس:</b> /admin ← إدارة الدروس ← المادة ← 📥 رفع دروس هنا، "
        "ثم أرسل ملفات PDF (عدة ملفات مرة واحدة). العنوان يؤخذ من اسم الملف أو من التعليق "
        "المرفق، ويمكنك تعديله بزر ✏️. للروابط: أرسل <code>العنوان | https://...</code>\n\n"
        "<b>الحذف آمن:</b> كل ما يُحذف يذهب إلى 🗑️ سلة المحذوفات ويمكن استرجاعه.")


# ════════════════════════════════════════════════════════════════
#  الموجّه الرئيسي لأزرار A:
# ════════════════════════════════════════════════════════════════

async def route(update: Update, context, args):
    q = update.callback_query
    uid = update.effective_user.id
    if not await is_admin(uid, context.bot):
        return await q.answer("❌ للمشرفين فقط.", show_alert=True)
    await catalog.load()
    sub = args[0] if args else "home"
    rest = args[1:]
    fn = SUBS.get(sub)
    if not fn:
        return await q.answer("؟")
    if sub in OWNER_ONLY and not is_owner(uid):
        return await q.answer("❌ للمالك فقط.", show_alert=True)
    if sub not in CONTENT_ALLOWED and await role_of(uid, context.bot) == "content":
        return await q.answer("❌ هذا القسم للمشرف العام.", show_alert=True)
    return await fn(update, context, rest)


async def a_home(update, context, args):
    clear_await(context)
    context.user_data.pop("upl", None)
    text, markup = await _menu(update.effective_user.id, context.bot)
    await safe_edit(update.callback_query.message, text, markup)


async def a_close(update, context, args):
    clear_await(context)
    context.user_data.pop("upl", None)
    context.user_data.pop("mv", None)
    await safe_edit(update.callback_query.message, "✅ أُغلقت اللوحة. (/admin لفتحها من جديد)")


# ════════════════════════════════════════════════════════════════
#  الدروس: شجرة الإدارة
# ════════════════════════════════════════════════════════════════

def _cancel_kb(back):
    return kb([("❌ إلغاء", back)])


async def a_node(update, context, args):
    """A:n:<nid|root>[:page]"""
    q = update.callback_query
    clear_await(context)
    nid = args[0] if args else "root"
    page = int(args[1]) if len(args) > 1 and args[1].isdigit() else 0
    node = None if nid == "root" else catalog.node(nid)
    if nid != "root" and not node:
        return await safe_edit(q.message, "⚠️ غير موجود.", kb([("⬅️", "A:n:root")]))
    mv = context.user_data.get("mv")
    mv_les = catalog.lesson(mv) if mv else None
    rows = []
    banner = ""
    if mv_les:
        banner = f"🚚 <b>وضع النقل:</b> «{esc(mv_les['title'])}»\nتنقّل إلى المادة الهدف واضغط 📌.\n\n"

    if node and node["kind"] == "subj":
        items = catalog.lessons_of(nid)
        start = page * 15
        for l in items[start:start + 15]:
            rows.append([(f"{CAT_ICON.get(l.get('cat'), '📄')} {l['title']}"[:60], f"A:l:{l['id']}")])
        rows.append(pager_row(f"A:n:{nid}:", page, len(items), 15))
        if mv_les and mv_les["subj"] != nid:
            rows.append([("📌 انقل الدرس إلى هنا", f"A:mvh:{nid}")])
        rows.append([("📥 رفع دروس هنا", f"A:upl:{nid}")])
        rows.append([("✏️ تسمية", f"A:ren:{nid}"), ("⬆️", f"A:up:{nid}"), ("⬇️", f"A:dn:{nid}"),
                     ("🗑️ حذف", f"A:del:{nid}")])
        title = f"📖 <b>{esc(catalog.path_text(nid))}</b>\nعدد العناصر: {len(items)} — اضغط على درس لإدارته:"
    else:
        kids = catalog.children(nid)
        for k in kids:
            rows.append([(f"▶️ {k['name']} · {catalog.count_lessons(k['id'])}", f"A:n:{k['id']}")])
        next_kind = "year" if node is None else KINDS[min(KINDS.index(node["kind"]) + 1, 3)]
        rows.append([(f"➕ إضافة {KIND_LABEL[next_kind]}", f"A:add:{nid}")])
        if node:
            rows.append([("✏️ تسمية", f"A:ren:{nid}"), ("⬆️", f"A:up:{nid}"), ("⬇️", f"A:dn:{nid}"),
                         ("🗑️ حذف", f"A:del:{nid}")])
        title = (f"📚 <b>{esc(catalog.path_text(nid))}</b>" if node else "📚 <b>إدارة الدروس</b>") + \
                f"\nاختر {KIND_LABEL[next_kind]} أو أضف جديداً:"
    back = "A:home" if node is None else (f"A:n:{node['parent']}" if node.get("parent") else "A:n:root")
    nav = [("⬅️ رجوع", back), ("🛠️ اللوحة", "A:home")]
    if mv_les:
        nav.insert(0, ("✖️ إلغاء النقل", f"A:mvx:{nid}"))
    rows.append(nav)
    await safe_edit(q.message, banner + title, kb(*rows))


async def a_add_node(update, context, args):
    nid = args[0]
    parent = None if nid == "root" else catalog.node(nid)
    kind = "year" if parent is None else KINDS[min(KINDS.index(parent["kind"]) + 1, 3)]
    set_await(context, "a_add_node", parent=nid)
    where = f" داخل <b>{esc(catalog.path_text(nid))}</b>" if parent else ""
    await safe_edit(update.callback_query.message,
                    f"✏️ اكتب اسم {KIND_LABEL[kind]} الجديد{where}.\n"
                    "<i>يمكنك كتابة عدة أسماء، كل اسم في سطر، لإضافتها دفعة واحدة.</i>",
                    _cancel_kb(f"A:n:{nid}"))


@on_await("a_add_node", admin=True)
async def a_add_node_input(update: Update, context, state):
    parent = state["parent"]
    names = [n.strip() for n in update.message.text.split("\n") if n.strip()][:30]
    created = []
    for n in names:
        created.append(await catalog.add_node(parent, n[:60]))
    await _audit(update, f"أضاف {len(created)} قسماً في {catalog.path_text(parent) if parent != 'root' else 'الجذر'}")
    rows = [[(f"▶️ {catalog.node(c)['name']}", f"A:n:{c}")] for c in created]
    rows.append([("⬅️ رجوع", f"A:n:{parent}")])
    await update.message.reply_text(f"✅ أُضيف {len(created)}:", reply_markup=kb(*rows))


async def a_rename(update, context, args):
    nid = args[0]
    set_await(context, "a_rename", nid=nid)
    await safe_edit(update.callback_query.message,
                    f"✏️ الاسم الحالي: <b>{esc(catalog.node(nid)['name'])}</b>\nاكتب الاسم الجديد:",
                    _cancel_kb(f"A:n:{nid}"))


@on_await("a_rename", admin=True)
async def a_rename_input(update, context, state):
    nid = state["nid"]
    if not catalog.node(nid):
        return await update.message.reply_text("⚠️ لم يعد موجوداً.")
    old = catalog.node(nid)["name"]
    await catalog.rename_node(nid, update.message.text.strip()[:60])
    await _audit(update, f"أعاد تسمية «{old}» إلى «{catalog.node(nid)['name']}»")
    await update.message.reply_text("✅ تم.", reply_markup=kb([("⬅️ رجوع", f"A:n:{nid}")]))


async def a_move_up(update, context, args):
    await catalog.move_node(args[0], -1)
    n = catalog.node(args[0])
    await a_node(update, context, [n["parent"] or "root"])


async def a_move_down(update, context, args):
    await catalog.move_node(args[0], +1)
    n = catalog.node(args[0])
    await a_node(update, context, [n["parent"] or "root"])


async def a_delete_node(update, context, args):
    nid = args[0]
    cnt = catalog.count_lessons(nid)
    await safe_edit(update.callback_query.message,
                    f"⚠️ <b>تأكيد الحذف</b>\n\n{esc(catalog.path_text(nid))}\n"
                    f"يحتوي <b>{cnt}</b> درساً.\n\nسيُنقل إلى 🗑️ سلة المحذوفات (يمكن استرجاعه).",
                    kb([("✅ نعم، احذف", f"A:delok:{nid}")], [("❌ تراجع", f"A:n:{nid}")]))


async def a_delete_node_ok(update, context, args):
    nid = args[0]
    n = catalog.node(nid)
    if not n:
        return await update.callback_query.answer("حُذف مسبقاً")
    label, parent = catalog.path_text(nid), n.get("parent") or "root"
    cnt = await catalog.delete_node(nid, by=update.effective_user.id)
    await _audit(update, f"حذف «{label}» ({cnt} درساً)")
    await update.callback_query.answer(f"🗑️ حُذف ({cnt} درساً) — في السلة")
    await a_node(update, context, [parent])


# ── درس واحد ──

async def a_lesson(update, context, args):
    lid = args[0]
    les = catalog.lesson(lid)
    q = update.callback_query
    if not les:
        return await safe_edit(q.message, "⚠️ الدرس غير موجود.", kb([("🛠️ اللوحة", "A:home")]))
    dl = (await users.downloads()).get(lid, 0)
    s = await users.lesson_social(update.effective_user.id, lid)
    added = datetime.fromtimestamp(les["added"], config.TZ).strftime("%Y-%m-%d") if les.get("added") else "—"
    text = (f"{CAT_ICON.get(les.get('cat'), '📄')} <b>{esc(les['title'])}</b>\n"
            f"<i>{esc(catalog.path_text(les['subj']))}</i>\n\n"
            f"🏷️ {CATS.get(les.get('cat'), '')}  ·  {'🔗 رابط' if les.get('url') else '📎 ملف'}\n"
            f"📥 تحميلات: {dl}  ·  ❤️ {s['likes']}  ·  📅 {added}")
    await safe_edit(q.message, text, kb(
        [("✏️ العنوان", f"A:lt:{lid}"), ("🏷️ التصنيف", f"A:lc:{lid}")],
        [("⬆️ أعلى", f"A:lu:{lid}"), ("⬇️ أسفل", f"A:ld:{lid}"), ("🚚 نقل", f"A:lm:{lid}")],
        [("👁️ معاينة", f"L:{lid}"), ("🗑️ حذف", f"A:lx:{lid}")],
        [("🤖 ولّد أسئلة للبنك", f"A:gq:{lid}"), ("🧹 ذاكرة المساعد", f"A:aic:{lid}")] if les.get("file") else None,
        [("⬅️ رجوع", f"A:n:{les['subj']}")]))


async def a_lesson_title(update, context, args):
    lid = args[0]
    set_await(context, "a_lesson_title", lid=lid)
    les = catalog.lesson(lid)
    await update.effective_message.reply_text(
        f"✏️ العنوان الحالي: <b>{esc(les['title'])}</b>\nاكتب العنوان الجديد:",
        reply_markup=_cancel_kb(f"A:l:{lid}"))


@on_await("a_lesson_title", admin=True)
async def a_lesson_title_input(update, context, state):
    lid = state["lid"]
    if not catalog.lesson(lid):
        return await update.message.reply_text("⚠️ الدرس غير موجود.")
    await catalog.update_lesson(lid, title=update.message.text.strip()[:200])
    await update.message.reply_text("✅ تم تعديل العنوان.", reply_markup=kb([("📄 الدرس", f"A:l:{lid}")]))
    if context.user_data.get("upl"):
        await update.message.reply_text("📥 ما زال وضع الرفع نشطاً — أرسل الملف التالي.",
                                        reply_markup=_upl_kb(context.user_data["upl"]))


async def a_lesson_cat(update, context, args):
    lid = args[0]
    order = list(CATS)
    cur = catalog.lesson(lid).get("cat", "dars")
    await catalog.update_lesson(lid, cat=order[(order.index(cur) + 1) % len(order)] if cur in order else "dars")
    await a_lesson(update, context, [lid])


async def a_lesson_shift(update, context, args, delta):
    await catalog.shift_lesson(args[0], delta)
    await a_node(update, context, [catalog.lesson(args[0])["subj"]])


async def a_lesson_move(update, context, args):
    context.user_data["mv"] = args[0]
    await a_node(update, context, ["root"])


async def a_move_here(update, context, args):
    lid = context.user_data.pop("mv", None)
    if not lid or not catalog.lesson(lid):
        return await update.callback_query.answer("لا يوجد درس للنقل")
    await catalog.move_lesson(lid, args[0])
    await _audit(update, f"نقل «{catalog.lesson(lid)['title']}» إلى {catalog.path_text(args[0])}")
    await update.callback_query.answer("✅ نُقل")
    await a_node(update, context, [args[0]])


async def a_move_cancel(update, context, args):
    context.user_data.pop("mv", None)
    await a_node(update, context, args or ["root"])


async def a_lesson_delete(update, context, args):
    les = catalog.lesson(args[0])
    if not les:
        return await update.callback_query.answer("حُذف مسبقاً")
    await safe_edit(update.callback_query.message,
                    f"🗑️ حذف «<b>{esc(les['title'])}</b>»؟\n<i>يذهب إلى سلة المحذوفات.</i>",
                    kb([("✅ احذف", f"A:lxok:{les['id']}"), ("❌ تراجع", f"A:l:{les['id']}")]))


async def a_lesson_delete_ok(update, context, args):
    les = await catalog.delete_lesson(args[0], by=update.effective_user.id)
    if les:
        await _audit(update, f"حذف درس «{les['title']}»")
        await update.callback_query.answer("🗑️ حُذف — في السلة")
        await a_node(update, context, [les["subj"]])


# ════════════════════════════════════════════════════════════════
#  وضع الرفع
# ════════════════════════════════════════════════════════════════

def _upl_kb(upl):
    return kb(
        [(f"🏷️ التصنيف: {CATS[upl['cat']]}", "A:uc")],
        [("✅ إنهاء", "A:ud"), ("📂 عرض المادة", f"A:n:{upl['subj']}")],
    )


def _upl_text(upl):
    return (f"📥 <b>وضع الرفع نشط</b>\n📚 {esc(catalog.path_text(upl['subj']))}\n"
            f"🏷️ {CATS[upl['cat']]}  ·  ✅ أُضيف: <b>{len(upl['added'])}</b>\n\n"
            "• أرسل ملفات PDF الآن (يمكن عدة ملفات دفعة واحدة).\n"
            "• العنوان = نص التعليق المرفق، أو اسم الملف إن لم يوجد تعليق.\n"
            "• لإضافة رابط: <code>العنوان | https://...</code>\n"
            "• اضغط ✅ إنهاء عند الانتهاء لإشعار الطلاب.")


async def a_upload_mode(update, context, args):
    nid = args[0]
    clear_await(context)
    upl = {"subj": nid, "cat": "dars", "added": []}
    context.user_data["upl"] = upl
    await safe_edit(update.callback_query.message, _upl_text(upl), _upl_kb(upl))


async def a_upload_cat(update, context, args):
    upl = context.user_data.get("upl")
    if not upl:
        return await update.callback_query.answer("وضع الرفع غير نشط")
    order = list(CATS)
    upl["cat"] = order[(order.index(upl["cat"]) + 1) % len(order)]
    await safe_edit(update.callback_query.message, _upl_text(upl), _upl_kb(upl))


def _title_from(msg) -> str:
    if msg.caption and msg.caption.strip():
        return msg.caption.strip().split("\n")[0][:200]
    name = (msg.document.file_name if msg.document else "") or "درس"
    base = os.path.splitext(name)[0]
    return " ".join(base.replace("_", " ").replace("-", " - ").split())[:200] or "درس"


async def handle_upload(update: Update, context) -> bool:
    """يعالج رسالة المشرف في وضع الرفع. يعيد True إن عالجها."""
    upl = context.user_data.get("upl")
    msg = update.effective_message
    if not upl or not catalog.node(upl["subj"]):
        return False
    file_id = None
    if msg.document:
        file_id = msg.document.file_id
    elif msg.video:
        file_id = None  # الفيديوهات تُرسل كروابط فقط حالياً
    if file_id:
        title = _title_from(msg)
        lid = await catalog.add_lesson(upl["subj"], title, file_id=file_id, cat=upl["cat"],
                                       by=update.effective_user.id)
        upl["added"].append(lid)
        await msg.reply_text(f"✅ #{len(upl['added'])} {CAT_ICON[upl['cat']]} <b>{esc(title)}</b>",
                             reply_markup=kb([("✏️ تعديل العنوان", f"A:lt:{lid}"),
                                              ("🗑️ حذف", f"A:lxq:{lid}")]))
        return True
    if msg.text and "|" in msg.text:
        title, url = [x.strip() for x in msg.text.split("|", 1)]
        if url.startswith("http://") or url.startswith("https://"):
            lid = await catalog.add_lesson(upl["subj"], title or "رابط", url=url, cat=upl["cat"],
                                           by=update.effective_user.id)
            upl["added"].append(lid)
            await msg.reply_text(f"✅ #{len(upl['added'])} 🔗 <b>{esc(title)}</b>",
                                 reply_markup=kb([("🗑️ حذف", f"A:lxq:{lid}")]))
            return True
    await msg.reply_text("📥 أنت في وضع الرفع: أرسل ملفاً، أو رابطاً بصيغة <code>العنوان | https://...</code>",
                         reply_markup=_upl_kb(upl))
    return True


async def a_upload_quick_delete(update, context, args):
    les = await catalog.delete_lesson(args[0], by=update.effective_user.id)
    upl = context.user_data.get("upl")
    if upl and args[0] in upl["added"]:
        upl["added"].remove(args[0])
    if les:
        await safe_edit(update.callback_query.message, f"🗑️ حُذف: {esc(les['title'])}")


async def a_upload_done(update, context, args):
    upl = context.user_data.pop("upl", None)
    q = update.callback_query
    if not upl or not upl["added"]:
        return await safe_edit(q.message, "✅ أُغلق وضع الرفع (لم يُضَف شيء).", kb([("🛠️ اللوحة", "A:home")]))
    added = [i for i in upl["added"] if catalog.lesson(i)]
    await _audit(update, f"رفع {len(added)} درساً إلى {catalog.path_text(upl['subj'])}")
    context.user_data["notify"] = {"subj": upl["subj"], "ids": added}
    year = catalog.ancestor_of_kind(upl["subj"], "year")
    await safe_edit(q.message,
                    f"✅ أُضيف <b>{len(added)}</b> عنصراً إلى\n{esc(catalog.path_text(upl['subj']))}\n\nهل نُشعر الطلاب؟",
                    kb([(f"📢 طلاب {year['name']}" if year else "📢 طلاب السنة", "A:nt:y")],
                       [("📢 كل الطلاب", "A:nt:a")],
                       [("🔕 بدون إشعار", "A:nt:n")]))


async def a_notify(update, context, args):
    q = update.callback_query
    info = context.user_data.pop("notify", None)
    if not info:
        return await q.answer("انتهت صلاحية هذا الطلب")
    if args[0] == "n":
        return await safe_edit(q.message, "✅ تم بدون إشعار.", kb([("🛠️ اللوحة", "A:home")]))
    year = catalog.ancestor_of_kind(info["subj"], "year")
    year_id = year["id"] if (args[0] == "y" and year) else None
    les = [catalog.lesson(i) for i in info["ids"] if catalog.lesson(i)]
    lines = ["📚 <b>دروس جديدة!</b>\n", f"📖 {esc(catalog.path_text(info['subj']))}\n"]
    for l in les[:10]:
        lines.append(f"{CAT_ICON.get(l['cat'], '📄')} {esc(l['title'])}")
    if len(les) > 10:
        lines.append(f"… و{len(les) - 10} أخرى")
    markup = kb([("📂 افتح المادة", f"N:{info['subj']}")])
    targets = await users.audience("lessons", year_id)
    await safe_edit(q.message, f"⏳ جاري الإشعار ({len(targets)} طالباً)...")
    context.application.create_task(
        _broadcast_task(context, q.message, targets, text="\n".join(lines), markup=markup))


# ════════════════════════════════════════════════════════════════
#  الإرسال الجماعي (بلا تجاوز حدود تيليغرام)
# ════════════════════════════════════════════════════════════════

async def send_bulk(bot, targets, *, text=None, markup=None, copy_from=None, progress=None):
    ok = fail = 0
    dead = []
    for i, uid in enumerate(targets):
        for attempt in range(3):
            try:
                if copy_from:
                    await bot.copy_message(uid, copy_from[0], copy_from[1], reply_markup=markup)
                else:
                    await bot.send_message(uid, text, reply_markup=markup,
                                           disable_web_page_preview=True)
                ok += 1
                break
            except RetryAfter as e:
                await asyncio.sleep(e.retry_after + 1)
            except Forbidden:
                dead.append(uid); fail += 1
                break
            except BadRequest as e:
                if "chat not found" in str(e).lower():
                    dead.append(uid)
                fail += 1
                break
            except Exception:
                if attempt == 2:
                    fail += 1
                await asyncio.sleep(1)
        await asyncio.sleep(0.05)  # ≈ 20 رسالة/ثانية
        if progress and (i + 1) % 25 == 0:
            await progress(i + 1, len(targets))
    if dead:
        await users.remove_users(dead)
    return ok, fail, len(dead)


async def _broadcast_task(context, status_msg, targets, **kw):
    async def progress(done, total):
        try:
            pct = done * 100 // total
            await status_msg.edit_text(f"⏳ جاري الإرسال... {progress_bar(pct)} {done}/{total}")
        except Exception:
            pass
    try:
        ok, fail, dead = await send_bulk(context.bot, targets, progress=progress, **kw)
        await status_msg.edit_text(
            f"✅ <b>اكتمل الإرسال</b>\n\n📬 وصل: <b>{ok}</b>\n⚠️ فشل: <b>{fail}</b>"
            + (f"\n🚫 أوقفوا البوت (حُذفوا من القائمة): {dead}" if dead else ""),
            reply_markup=kb([("🛠️ اللوحة", "A:home")]))
    except Exception as e:
        log.exception("broadcast failed")
        try:
            await status_msg.reply_text(f"⚠️ توقف الإرسال: {esc(str(e)[:200])}")
        except Exception:
            pass


# ── الإعلان ──

async def a_broadcast(update, context, args):
    set_await(context, "a_bc")
    n = len(await content.sched_list())
    await safe_edit(update.callback_query.message,
                    "📢 <b>إعلان جديد</b>\n\nأرسل الإعلان الآن كما تريده أن يصل: نص، صورة مع تعليق، ملف، "
                    "صوت... (سيُنسخ كما هو).",
                    kb([(f"🗓️ الإعلانات المجدولة ({n})", "A:bl")] if n else None, [("❌ إلغاء", "A:home")]))


@on_await("a_bc", any_type=True, admin=True)
async def a_broadcast_input(update: Update, context, state):
    msg = update.effective_message
    context.user_data["bc"] = {"chat": msg.chat_id, "mid": msg.message_id}
    years = catalog.children("root")
    rows = [[("👥 كل الطلاب", "A:bt:all")]]
    rows += [[(f"🎓 {y['name']} فقط", f"A:bt:{y['id']}")] for y in years]
    rows.append([("❌ إلغاء", "A:home")])
    await msg.reply_text("👆 هذه معاينة الإعلان.\n\n<b>لمن نرسله؟</b>", reply_markup=kb(*rows))


async def a_broadcast_target(update, context, args):
    bc = context.user_data.get("bc")
    if not bc:
        return await update.callback_query.answer("انتهت الصلاحية، أعد المحاولة")
    year_id = None if args[0] == "all" else args[0]
    targets = await users.audience(None, year_id)
    bc["targets"] = targets
    who = "كل الطلاب" if not year_id else catalog.node(year_id)["name"]
    bc["year"] = year_id
    await safe_edit(update.callback_query.message,
                    f"📢 الإرسال إلى <b>{esc(who)}</b> ({len(targets)} طالباً):",
                    kb([("✅ أرسل الآن", "A:bgo")], [("⏰ جدولة لوقت لاحق", "A:bsch")], [("❌ إلغاء", "A:home")]))


async def a_broadcast_schedule(update, context, args):
    if not context.user_data.get("bc"):
        return await update.callback_query.answer("انتهت الصلاحية")
    set_await(context, "a_bc_when")
    await safe_edit(update.callback_query.message,
                    "⏰ <b>متى يُرسل؟</b> اكتب الوقت بإحدى الصيغ:\n"
                    "<code>18:30</code> (اليوم، أو غداً إن مضى)\n<code>غدا 07:00</code>\n"
                    "<code>05/12 18:30</code>\n<code>2026-12-05 18:30</code>\n\n"
                    "<i>⚠️ لا تحذف رسالة الإعلان من محادثتك مع البوت قبل موعد الإرسال.</i>",
                    _cancel_kb("A:home"))


@on_await("a_bc_when", admin=True)
async def a_broadcast_when_input(update: Update, context, state):
    import time as _t
    bc = context.user_data.get("bc")
    if not bc:
        return await update.message.reply_text("⚠️ انتهت الصلاحية، ابدأ الإعلان من جديد.")
    when = content.parse_when(update.message.text)
    if not when or when.timestamp() <= _t.time() + 30:
        set_await(context, "a_bc_when")
        return await update.message.reply_text("⚠️ لم أفهم الوقت أو أنه مضى. مثال: <code>غدا 07:00</code>")
    bc["when"] = int(when.timestamp())
    await update.message.reply_text(
        f"⏰ سيُرسل الإعلان: <b>{when.strftime('%Y-%m-%d %H:%M')}</b> (توقيت الجزائر). تأكيد؟",
        reply_markup=kb([("✅ جدولة", "A:bsok")], [("❌ إلغاء", "A:home")]))


async def a_broadcast_schedule_ok(update, context, args):
    bc = context.user_data.pop("bc", None)
    if not bc or "when" not in bc:
        return await update.callback_query.answer("انتهت الصلاحية")
    await content.sched_add(bc["when"], {"chat": bc["chat"], "mid": bc["mid"], "year": bc.get("year"),
                                         "by": update.effective_user.id,
                                         "name": update.effective_user.full_name or ""})
    await _audit(update, "جدول إعلاناً")
    await safe_edit(update.callback_query.message, "✅ جُدول الإعلان.",
                    kb([("🗓️ الإعلانات المجدولة", "A:bl")], [("🛠️ اللوحة", "A:home")]))


async def a_broadcast_list(update, context, args):
    from datetime import datetime as _dt
    items = await content.sched_list()
    rows = []
    for i, (ts, it, _raw) in enumerate(items):
        y = catalog.node(it.get("year"))
        label = _dt.fromtimestamp(ts, config.TZ).strftime("%m-%d %H:%M") + (f" · {y['name']}" if y else " · الكل")
        rows.append([(f"🗑️ {label} — {it.get('name', '')[:12]}", f"A:bsx:{i}")])
    rows.append([("➕ إعلان جديد", "A:b"), ("🛠️ اللوحة", "A:home")])
    await safe_edit(update.callback_query.message,
                    "🗓️ <b>الإعلانات المجدولة</b>\nاضغط على إعلان لإلغائه:" if items else "🗓️ لا إعلانات مجدولة.",
                    kb(*rows))


async def a_broadcast_cancel(update, context, args):
    items = await content.sched_list()
    i = int(args[0])
    if 0 <= i < len(items) and await content.sched_cancel(items[i][2]):
        await _audit(update, "ألغى إعلاناً مجدولاً")
        await update.callback_query.answer("🗑️ أُلغي")
    await a_broadcast_list(update, context, [])


async def a_broadcast_go(update, context, args):
    bc = context.user_data.pop("bc", None)
    if not bc or "targets" not in bc:
        return await update.callback_query.answer("انتهت الصلاحية")
    await _audit(update, f"أرسل إعلاناً إلى {len(bc['targets'])} طالباً")
    await safe_edit(update.callback_query.message, f"⏳ جاري الإرسال إلى {len(bc['targets'])}...")
    context.application.create_task(_broadcast_task(
        context, update.callback_query.message, bc["targets"], copy_from=(bc["chat"], bc["mid"])))


# ════════════════════════════════════════════════════════════════
#  الاستطلاع
# ════════════════════════════════════════════════════════════════

async def a_poll(update, context, args):
    p = await content.poll_doc.get()
    q = update.callback_query
    rows = [[("➕ استطلاع جديد", "A:pn")]]
    text = "🗳️ <b>الاستطلاع</b>\n\n"
    if p.get("question"):
        counts, total = await content.poll_counts()
        text += f"{'🟢 مفتوح' if p.get('active') else '🔒 مغلق'}\n<b>{esc(p['question'])}</b>\nالمشاركون: {total}\n\n"
        for i, opt in enumerate(p["options"]):
            pct = round(counts[i] * 100 / total) if total else 0
            text += f"{esc(opt)}\n{progress_bar(pct)} {counts[i]} ({pct}%)\n"
        if p.get("active"):
            rows.insert(0, [("🔒 إغلاق الاستطلاع", "A:pc")])
        rows.insert(0, [("🔄 تحديث النتائج", "A:p")])
    else:
        text += "لا يوجد استطلاع."
    rows.append([("🛠️ اللوحة", "A:home")])
    await safe_edit(q.message, text, kb(*rows))


async def a_poll_new(update, context, args):
    set_await(context, "a_poll")
    await safe_edit(update.callback_query.message,
                    "🗳️ اكتب الاستطلاع: <b>السطر الأول السؤال</b>، ثم كل خيار في سطر:\n\n"
                    "<i>مثال:\nما أنسب موعد للمراجعة الجماعية؟\nالسبت صباحاً\nالأحد مساءً\nالثلاثاء</i>",
                    _cancel_kb("A:p"))


@on_await("a_poll", admin=True)
async def a_poll_input(update, context, state):
    lines = [l.strip() for l in update.message.text.split("\n") if l.strip()]
    if len(lines) < 3:
        set_await(context, "a_poll")
        return await update.message.reply_text("⚠️ يلزم سؤال + خياران على الأقل. أعد الكتابة:")
    question, options = lines[0], lines[1:11]
    await content.poll_create(question, options)
    p = await content.poll_doc.get()
    markup = kb(*[[(o, f"POLL:{p['id']}:{i}")] for i, o in enumerate(options)])
    targets = await users.audience()
    await _audit(update, f"أطلق استطلاعاً: {question}")
    status = await update.message.reply_text(f"⏳ إرسال الاستطلاع إلى {len(targets)}...")
    context.application.create_task(_broadcast_task(
        context, status, targets, text=f"🗳️ <b>استطلاع رأي</b>\n\n{esc(question)}\n\nاختر 👇", markup=markup))


async def a_poll_close(update, context, args):
    await content.poll_close()
    await _audit(update, "أغلق الاستطلاع")
    await a_poll(update, context, [])


# ════════════════════════════════════════════════════════════════
#  الكويز
# ════════════════════════════════════════════════════════════════

async def a_quiz(update, context, args):
    page = int(args[0]) if args and args[0].isdigit() else 0
    items = await content.quiz_items()
    rows = [[(f"{i + 1}. {'📚 ' if it.get('subj') else ''}{it['q'][:42]}", f"A:qv:{it['id']}")]
            for i, it in enumerate(items)][page * 10:(page + 1) * 10]
    rows.append(pager_row("A:q:", page, len(items), 10))
    rows.append([("➕ سؤال واحد", "A:qa"), ("📥 إضافة جماعية", "A:qb")])
    rows.append([("🛠️ اللوحة", "A:home")])
    linked = sum(1 for it in items if it.get("subj"))
    await safe_edit(update.callback_query.message,
                    f"📝 <b>بنك الأسئلة</b> ({len(items)})\n📚 مربوطة بمواد: {linked}  ·  🌐 عامة: {len(items) - linked}",
                    kb(*rows))


async def a_quiz_view(update, context, args):
    it = await content.quiz_get(int(args[0]))
    if not it:
        return await update.callback_query.answer("غير موجود")
    ch = "\n".join(f"{'✅' if i == it['answer'] else '▫️'} {esc(c)}" for i, c in enumerate(it["choices"]))
    text = f"❓ <b>{esc(it['q'])}</b>\n\n{ch}\n\n⭐ {it.get('points', 1)} نقطة"
    if it.get("explain"):
        text += f"\n💡 {esc(it['explain'])}"
    subj = catalog.node(it.get("subj"))
    text += f"\n📚 {esc(catalog.path_text(subj['id']))}" if subj else "\n🌐 سؤال عام"
    await safe_edit(update.callback_query.message, text,
                    kb([("📚 تغيير المادة", f"A:qm:{it['id']}")],
                       [("🗑️ حذف", f"A:qx:{it['id']}"), ("⬅️ رجوع", "A:q:0")]))


async def a_quiz_delete(update, context, args):
    await safe_edit(update.callback_query.message, "🗑️ حذف هذا السؤال نهائياً؟",
                    kb([("✅ احذف", f"A:qxok:{args[0]}"), ("❌ تراجع", f"A:qv:{args[0]}")]))


async def a_quiz_delete_ok(update, context, args):
    await content.quiz_delete(int(args[0]))
    await _audit(update, f"حذف سؤال كويز #{args[0]}")
    await update.callback_query.answer("🗑️ حُذف")
    await a_quiz(update, context, ["0"])


async def a_quiz_add(update, context, args):
    context.user_data["qd"] = {}
    set_await(context, "a_quiz_q")
    await safe_edit(update.callback_query.message, "📝 <b>سؤال جديد — 1/4</b>\n\nاكتب نص السؤال:",
                    _cancel_kb("A:q:0"))


@on_await("a_quiz_q", admin=True)
async def a_quiz_q_input(update, context, state):
    context.user_data["qd"] = {"q": update.message.text.strip()[:300]}
    set_await(context, "a_quiz_c")
    await update.message.reply_text("📝 <b>2/4</b> — اكتب الخيارات، <b>كل خيار في سطر</b> (2 إلى 6):",
                                    reply_markup=_cancel_kb("A:q:0"))


@on_await("a_quiz_c", admin=True)
async def a_quiz_c_input(update, context, state):
    ch = [l.strip()[:60] for l in update.message.text.split("\n") if l.strip()]
    if not 2 <= len(ch) <= 6:
        set_await(context, "a_quiz_c")
        return await update.message.reply_text("⚠️ يلزم من 2 إلى 6 خيارات، كل خيار في سطر. أعد الكتابة:")
    context.user_data.setdefault("qd", {})["choices"] = ch
    await update.message.reply_text("📝 <b>3/4</b> — اضغط على <b>الإجابة الصحيحة</b>:",
                                    reply_markup=kb(*[[(c, f"A:qc:{i}")] for i, c in enumerate(ch)]))


async def a_quiz_correct(update, context, args):
    qd = context.user_data.get("qd")
    if not qd or "choices" not in qd:
        return await update.callback_query.answer("انتهت الصلاحية")
    qd["answer"] = int(args[0])
    await safe_edit(update.callback_query.message, "⭐ كم نقطة لهذا السؤال؟",
                    kb([(str(n), f"A:qp:{n}") for n in (1, 2, 3, 5)]))


async def a_quiz_points(update, context, args):
    qd = context.user_data.get("qd")
    if not qd or "answer" not in qd:
        return await update.callback_query.answer("انتهت الصلاحية")
    qd["points"] = int(args[0])
    set_await(context, "a_quiz_e")
    await safe_edit(update.callback_query.message,
                    "📝 <b>4/4</b> — اكتب <b>شرحاً أو دليلاً</b> للإجابة (يظهر للطالب بعد الإجابة)، أو تخطّ:",
                    kb([("⏭️ تخطّ", "A:qe")]))


@on_await("a_quiz_e", admin=True)
async def a_quiz_e_input(update, context, state):
    await _quiz_save(update, context, update.message.text.strip()[:400])


async def a_quiz_skip_explain(update, context, args):
    clear_await(context)
    await _quiz_save(update, context, "")


async def _quiz_save(update, context, explain):
    qd = context.user_data.get("qd")
    if not qd or "points" not in qd:
        return await update.effective_message.reply_text("⚠️ انتهت الصلاحية، ابدأ من جديد.")
    qd["explain"] = explain
    context.user_data["qpick"] = {"mode": "single"}
    t, k = _subject_picker("root", "single")
    await update.effective_message.reply_text(t, reply_markup=k)


# ── اختيار المادة لسؤال واحد / إضافة جماعية / تغيير مادة سؤال ──

_PICK_TITLE = {
    "single": "📚 <b>اربط السؤال بمادة</b> (ليظهر في «اختبار في مادة»)، أو اجعله عاماً:",
    "bulk": "📥 <b>الإضافة الجماعية</b> — اختر المادة التي ستُربط بها الأسئلة:",
    "move": "📚 اختر المادة الجديدة لهذا السؤال:",
}


def _subject_picker(nid, mode):
    node = None if nid == "root" else catalog.node(nid)
    rows = []
    for k in catalog.children(nid):
        if k["kind"] == "subj":
            rows.append([(f"✅ {k['name']}", f"A:qss:{k['id']}")])
        else:
            rows.append([(f"▶️ {k['name']}", f"A:qpk:{k['id']}")])
    rows.append([("🌐 سؤال عام (بلا مادة)", "A:qss:g")])
    back = "A:q:0" if node is None else (f"A:qpk:{node['parent']}" if node.get("parent") else "A:qpk:root")
    rows.append([("⬅️ رجوع", back), ("❌ إلغاء", "A:q:0")])
    where = f"\n<i>{esc(catalog.path_text(nid))}</i>" if node else ""
    return _PICK_TITLE.get(mode, "") + where, kb(*rows)


async def a_quiz_pick_nav(update, context, args):
    pick = context.user_data.get("qpick")
    if not pick:
        return await update.callback_query.answer("انتهت الصلاحية")
    t, k = _subject_picker(args[0], pick["mode"])
    await safe_edit(update.callback_query.message, t, k)


async def a_quiz_pick_select(update, context, args):
    pick = context.user_data.pop("qpick", None)
    q = update.callback_query
    if not pick:
        return await q.answer("انتهت الصلاحية")
    subj = None if args[0] == "g" else args[0]
    label = esc(catalog.path_text(subj)) if subj else "🌐 عام"
    if pick["mode"] == "single":
        qd = context.user_data.pop("qd", None)
        if not qd or "points" not in qd:
            return await q.answer("انتهت الصلاحية")
        if subj:
            qd["subj"] = subj
        qid = await content.quiz_add(qd)
        await _audit(update, f"أضاف سؤال كويز: {qd['q'][:50]}")
        return await safe_edit(q.message, f"✅ حُفظ السؤال #{qid}\n{label}",
                               kb([("➕ سؤال آخر", "A:qa"), ("📝 بنك الأسئلة", "A:q:0")]))
    if pick["mode"] == "move":
        await content.quiz_update(pick["qid"], subj=subj)
        await q.answer("✅ تم")
        return await a_quiz_view(update, context, [str(pick["qid"])])
    # bulk
    set_await(context, "a_quiz_bulk", subj=subj)
    await safe_edit(q.message,
                    f"📥 <b>إضافة جماعية</b> ← {label}\n\n"
                    "أرسل الأسئلة في رسالة واحدة (أو عدة رسائل). <b>كل سؤال كتلة يفصلها سطر فارغ:</b>\n\n"
                    "<code>ما حكم الوضوء لصحة الصلاة؟\n"
                    "- سنة\n"
                    "+ فرض وشرط لصحتها\n"
                    "- مستحب\n"
                    "? لقوله تعالى: إذا قمتم إلى الصلاة...\n"
                    "* 2\n\n"
                    "السؤال الثاني...\n"
                    "+ الصحيح\n"
                    "- خطأ</code>\n\n"
                    "• <b>+</b> قبل الإجابة الصحيحة، <b>-</b> قبل الخاطئة (2 إلى 6 خيارات)\n"
                    "• <b>?</b> شرح اختياري  ·  <b>*</b> النقاط اختيارية (الافتراضي 2)",
                    _cancel_kb("A:q:0"))


async def a_quiz_bulk_start(update, context, args):
    context.user_data["qpick"] = {"mode": "bulk"}
    t, k = _subject_picker("root", "bulk")
    await safe_edit(update.callback_query.message, t, k)


async def a_quiz_move(update, context, args):
    context.user_data["qpick"] = {"mode": "move", "qid": int(args[0])}
    t, k = _subject_picker("root", "move")
    await safe_edit(update.callback_query.message, t, k)


@on_await("a_quiz_bulk", admin=True)
async def a_quiz_bulk_input(update: Update, context, state):
    good, errors = content.parse_bulk_quiz(update.message.text)
    subj = state.get("subj")
    if subj:
        for g in good:
            g["subj"] = subj
    n = await content.quiz_add_many(good) if good else 0
    if n:
        await _audit(update, f"أضاف {n} سؤالاً دفعة واحدة")
    set_await(context, "a_quiz_bulk", subj=subj)  # يبقى جاهزاً لرسالة أخرى
    text = f"✅ أُضيف <b>{n}</b> سؤالاً."
    if errors:
        text += "\n\n⚠️ <b>لم يُضف:</b>\n" + "\n".join(esc(e) for e in errors[:15])
    text += "\n\nيمكنك إرسال دفعة أخرى، أو اضغط إنهاء."
    await update.message.reply_text(text, reply_markup=kb([("✅ إنهاء", "A:q:0")]))


# ════════════════════════════════════════════════════════════════
#  التقويم والامتحانات
# ════════════════════════════════════════════════════════════════

async def a_cal(update, context, args):
    cal = await content.calendar()
    names = list(cal["sections"].keys())
    exams = await content.upcoming_exams(include_past=True)
    rows = [[(f"✏️ {n}", f"A:cs:{i}")] for i, n in enumerate(names)]
    rows.append([("➕ قسم جديد", "A:cn")])
    for e in exams[:15]:
        y = catalog.node(e.get("year"))
        rows.append([(f"🗑️ {e['date']} {e['title'][:25]}" + (f" ({y['name'][:10]})" if y else ""),
                      f"A:cx:{e['id']}")])
    rows.append([("➕ امتحان", "A:ce")])
    rows.append([("🛠️ اللوحة", "A:home")])
    await safe_edit(update.callback_query.message,
                    "🗓️ <b>التقويم</b>\n\n• اضغط ✏️ لتعديل قسم.\n• الامتحانات المضافة تظهر للطلاب بعدّ تنازلي "
                    "ويصلهم تذكير قبلها بأسبوع وبيوم. اضغط 🗑️ لحذف امتحان.\n\n"
                    "<i>«📖 ورد اليوم» و«📜 حديث اليوم» يُرسلان تلقائياً يومياً.</i>", kb(*rows))


async def a_cal_section(update, context, args):
    cal = await content.calendar()
    names = list(cal["sections"].keys())
    i = int(args[0])
    if not 0 <= i < len(names):
        return await update.callback_query.answer("غير موجود")
    set_await(context, "a_cal_set", name=names[i])
    await safe_edit(update.callback_query.message,
                    f"🗓️ <b>{esc(names[i])}</b>\n\nالمحتوى الحالي:\n{esc(cal['sections'][names[i]])}\n\n"
                    "✏️ أرسل المحتوى الجديد:",
                    kb([("🗑️ حذف القسم", f"A:cd:{i}")], [("❌ إلغاء", "A:c")]))


@on_await("a_cal_set", admin=True)
async def a_cal_set_input(update, context, state):
    await content.cal_set_section(state["name"], update.message.text.strip()[:3500])
    await _audit(update, f"عدّل قسم التقويم «{state['name']}»")
    await update.message.reply_text("✅ حُفظ.", reply_markup=kb([("🗓️ التقويم", "A:c")]))


async def a_cal_delete(update, context, args):
    clear_await(context)
    cal = await content.calendar()
    names = list(cal["sections"].keys())
    i = int(args[0])
    if 0 <= i < len(names):
        await content.cal_delete_section(names[i])
        await _audit(update, f"حذف قسم التقويم «{names[i]}»")
    await a_cal(update, context, [])


async def a_cal_new(update, context, args):
    set_await(context, "a_cal_new")
    await safe_edit(update.callback_query.message,
                    "➕ اكتب <b>اسم القسم في السطر الأول</b> ثم محتواه في الأسطر التالية:",
                    _cancel_kb("A:c"))


@on_await("a_cal_new", admin=True)
async def a_cal_new_input(update, context, state):
    lines = update.message.text.strip().split("\n", 1)
    name = lines[0].strip()[:40]
    text = lines[1].strip() if len(lines) > 1 else "—"
    await content.cal_set_section(name, text)
    await update.message.reply_text("✅ أُضيف القسم.", reply_markup=kb([("🗓️ التقويم", "A:c")]))


async def a_exam_new(update, context, args):
    set_await(context, "a_exam")
    await safe_edit(update.callback_query.message,
                    "➕ اكتب الامتحان بالصيغة:\n<code>اسم المادة | 2027-01-15</code>\n"
                    "<i>يمكن إضافة عدة امتحانات، كل واحد في سطر. التاريخ يقبل أيضاً 15/01/2027</i>",
                    _cancel_kb("A:c"))


@on_await("a_exam", admin=True)
async def a_exam_input(update, context, state):
    parsed, bad = [], []
    for line in update.message.text.split("\n"):
        if not line.strip():
            continue
        if "|" not in line:
            bad.append(line); continue
        title, d = [x.strip() for x in line.rsplit("|", 1)]
        day = content.parse_date(d)
        if not day or not title:
            bad.append(line); continue
        parsed.append((title[:60], day))
    if not parsed:
        set_await(context, "a_exam")
        return await update.message.reply_text("⚠️ لم أفهم أي سطر. الصيغة: <code>المادة | 2027-01-15</code>")
    context.user_data["exams_pending"] = parsed
    years = catalog.children("root")
    rows = [[("👥 لكل السنوات", "A:cey:all")]] + [[(y["name"], f"A:cey:{y['id']}")] for y in years]
    txt = "\n".join(f"• {esc(t)} — {d}" for t, d in parsed)
    if bad:
        txt += "\n\n⚠️ أسطر لم تُفهم:\n" + "\n".join(esc(b) for b in bad)
    await update.message.reply_text(f"{txt}\n\n<b>لأي سنة؟</b>", reply_markup=kb(*rows))


async def a_exam_year(update, context, args):
    parsed = context.user_data.pop("exams_pending", None)
    if not parsed:
        return await update.callback_query.answer("انتهت الصلاحية")
    year = None if args[0] == "all" else args[0]
    for t, d in parsed:
        await content.exam_add(t, d, year)
    await _audit(update, f"أضاف {len(parsed)} امتحاناً")
    await update.callback_query.answer(f"✅ أُضيف {len(parsed)}")
    await a_cal(update, context, [])


async def a_exam_delete(update, context, args):
    await content.exam_delete(int(args[0]))
    await update.callback_query.answer("🗑️ حُذف")
    await a_cal(update, context, [])


# ════════════════════════════════════════════════════════════════
#  جداول المحاضرات
# ════════════════════════════════════════════════════════════════

TT_HELP = ("أرسل الجدول، <b>كل حصة في سطر</b>:\n"
           "<code>اليوم | البداية-النهاية | المادة | القاعة | الأستاذ</code>\n\n"
           "<i>مثال:</i>\n<code>الأحد | 08:00-09:30 | فقه العبادات | المدرج 2 | أ. بن علي\n"
           "الأحد | 09:45-11:15 | أصول الفقه\n"
           "الإثنين | 8h-9h30 | علوم القرآن | قاعة 5</code>\n\n"
           "القاعة والأستاذ اختياريان. الإرسال <b>يستبدل</b> الجدول الحالي كله.")


async def a_tt(update, context, args):
    clear_await(context)
    tt = await content.timetable_all()
    rows = [[(f"📅 {catalog.path_text(nid)[-45:]} · {len(v)} حصة", f"A:tte:{nid}")]
            for nid, v in tt.items() if catalog.node(nid)]
    rows.append([("➕ جدول جديد / تعديل", "A:ttn:root")])
    rows.append([("🛠️ اللوحة", "A:home")])
    await safe_edit(update.callback_query.message,
                    "📅 <b>جداول المحاضرات</b>\n\nلكل تخصص جدوله (أو جدول واحد للسنة كلها). "
                    "يرى الطالب جدول تخصصه، وإن لم يوجد فجدول سنته، ويصله تذكير صباحي بمحاضرات اليوم.",
                    kb(*rows))


async def a_tt_nav(update, context, args):
    """اختيار السنة ثم التخصص."""
    nid = args[0]
    node = None if nid == "root" else catalog.node(nid)
    rows = []
    if node is None:
        rows += [[(f"▶️ {y['name']}", f"A:ttn:{y['id']}")] for y in catalog.children("root")]
        back = "A:tt"
        title = "📅 اختر السنة:"
    else:
        rows.append([(f"📅 جدول واحد لكل {node['name']}", f"A:tte:{nid}")])
        rows += [[(f"📅 {s['name']}", f"A:tte:{s['id']}")] for s in catalog.children(nid)]
        back = "A:ttn:root"
        title = f"📅 <b>{esc(node['name'])}</b>\nاختر التخصص:"
    rows.append([("⬅️ رجوع", back)])
    await safe_edit(update.callback_query.message, title, kb(*rows))


async def a_tt_edit(update, context, args):
    nid = args[0]
    if not catalog.node(nid):
        return await update.callback_query.answer("غير موجود")
    tt = await content.timetable_all()
    cur = tt.get(nid, [])
    set_await(context, "a_tt", nid=nid)
    lines = [f"📅 <b>{esc(catalog.path_text(nid))}</b>\n"]
    if cur:
        lines.append("<b>الجدول الحالي</b> (انسخه وعدّله ثم أرسله):\n<code>" + "\n".join(
            esc(" | ".join(x for x in (content.DAYS[e["day"]], e["start"] + ("-" + e["end"] if e["end"] else ""),
                                       e["subj"], e.get("room", ""), e.get("prof", "")) if x)) for e in cur) + "</code>\n")
    lines.append(TT_HELP)
    rows = [[("🗑️ حذف هذا الجدول", f"A:ttx:{nid}")]] if cur else []
    rows.append([("⬅️ رجوع", "A:tt")])
    await safe_edit(update.callback_query.message, "\n".join(lines), kb(*rows))


@on_await("a_tt", admin=True)
async def a_tt_input(update: Update, context, state):
    nid = state["nid"]
    good, bad = content.parse_timetable(update.message.text)
    if not good:
        set_await(context, "a_tt", nid=nid)
        return await update.message.reply_text("⚠️ لم أفهم أي سطر.\n\n" + TT_HELP)
    await content.timetable_set(nid, good)
    await _audit(update, f"حدّث جدول {catalog.path_text(nid)} ({len(good)} حصة)")
    text = f"✅ حُفظ الجدول: <b>{len(good)}</b> حصة."
    if bad:
        text += "\n\n⚠️ أسطر لم تُفهم (تجاهلتها):\n" + "\n".join(esc(b) for b in bad[:10])
    await update.message.reply_text(text, reply_markup=kb([("📅 الجداول", "A:tt")]))


async def a_tt_delete(update, context, args):
    await content.timetable_set(args[0], [])
    await _audit(update, f"حذف جدول {catalog.path_text(args[0])}")
    await update.callback_query.answer("🗑️ حُذف")
    await a_tt(update, context, [])


# ════════════════════════════════════════════════════════════════
#  القاموس
# ════════════════════════════════════════════════════════════════

async def a_terms(update, context, args):
    from .student import _sorted_terms
    page = int(args[0]) if args and args[0].isdigit() else 0
    t = await content.terms()
    names = _sorted_terms(t)
    btns = [(f"🗑️ {n[:25]}", f"A:tx:{i}") for i, n in enumerate(names)][page * 16:(page + 1) * 16]
    rows = pairs(btns, 2)
    rows.append(pager_row("A:t:", page, len(names), 16))
    rows.append([("➕ مصطلحات", "A:ta"), ("🛠️ اللوحة", "A:home")])
    await safe_edit(update.callback_query.message,
                    f"📚 <b>القاموس</b> ({len(names)})\nاضغط على مصطلح لحذفه.", kb(*rows))


async def a_term_add(update, context, args):
    set_await(context, "a_term")
    await safe_edit(update.callback_query.message,
                    "➕ اكتب المصطلحات بالصيغة:\n<code>المصطلح | التعريف</code>\n"
                    "<i>يمكن إضافة عدة مصطلحات، كل واحد في سطر.</i>", _cancel_kb("A:t:0"))


@on_await("a_term", admin=True)
async def a_term_input(update, context, state):
    n = 0
    for line in update.message.text.split("\n"):
        if "|" in line:
            term, d = [x.strip() for x in line.split("|", 1)]
            if term and d:
                await content.term_set(term[:60], d[:1500]); n += 1
    if not n:
        set_await(context, "a_term")
        return await update.message.reply_text("⚠️ الصيغة: <code>المصطلح | التعريف</code>")
    await _audit(update, f"أضاف {n} مصطلحاً")
    await update.message.reply_text(f"✅ أُضيف {n} مصطلحاً.", reply_markup=kb([("📚 القاموس", "A:t:0")]))


async def a_term_delete(update, context, args):
    from .student import _sorted_terms
    names = _sorted_terms(await content.terms())
    i = int(args[0])
    if 0 <= i < len(names):
        await content.term_delete(names[i])
        await _audit(update, f"حذف مصطلح «{names[i]}»")
        await update.callback_query.answer("🗑️ حُذف")
    await a_terms(update, context, ["0"])


# ════════════════════════════════════════════════════════════════
#  الإحصائيات
# ════════════════════════════════════════════════════════════════

async def stats_text() -> str:
    await catalog.load()
    all_u = await users.all_users()
    today, week, month = await users.dau(), await users.active_in_days(7), await users.active_in_days(30)
    dl = await users.downloads()
    top = sorted(dl.items(), key=lambda x: x[1], reverse=True)[:5]
    top_txt = "\n".join(f"  {i + 1}. {esc(catalog.lesson(l)['title'][:40])} — {n}"
                        for i, (l, n) in enumerate([t for t in top if catalog.lesson(t[0])])) or "  —"
    empty = [n for n in catalog.doc()["nodes"].values() if n["kind"] == "subj" and not n.get("items")]
    ai_today = await store.get(store.k("aistat", users.today()))
    quiz_n = len(await content.quiz_items())
    players = await store.zcard(users.K_POINTS())
    return (
        "📊 <b>الإحصائيات</b>\n\n"
        f"👥 الطلاب المسجّلون: <b>{len(all_u)}</b>\n"
        f"🟢 نشطون اليوم: <b>{today}</b>  ·  7 أيام: <b>{week}</b>  ·  30 يوماً: <b>{month}</b>\n\n"
        f"📚 الدروس: <b>{catalog.count_lessons()}</b>  ·  📥 التحميلات: <b>{sum(dl.values())}</b>\n"
        f"📭 مواد بلا دروس: <b>{len(empty)}</b>\n"
        f"📝 أسئلة الكويز: <b>{quiz_n}</b>  ·  🏆 المشاركون: <b>{players}</b>\n"
        f"🤖 أسئلة المساعد اليوم: <b>{ai_today or 0}</b>\n\n"
        f"🔥 <b>الأكثر تحميلاً:</b>\n{top_txt}"
    )


async def a_stats(update, context, args):
    await safe_edit(update.callback_query.message, await stats_text(),
                    kb([("📭 المواد الفارغة", "A:se")], [("🔄 تحديث", "A:s"), ("🛠️ اللوحة", "A:home")]))


async def a_stats_empty(update, context, args):
    empty = [n for n in catalog.doc()["nodes"].values() if n["kind"] == "subj" and not n.get("items")]
    rows = [[(catalog.path_text(n["id"], " › ")[-60:], f"A:n:{n['id']}")] for n in empty[:40]]
    rows.append([("⬅️ رجوع", "A:s")])
    await safe_edit(update.callback_query.message,
                    f"📭 <b>مواد بلا دروس</b> ({len(empty)}) — اضغط لفتحها والرفع إليها:", kb(*rows))


async def cmd_stats(update: Update, context):
    if update.effective_chat.id != config.ADMIN_CHAT_ID and not await is_admin(update.effective_user.id, context.bot):
        return
    await update.message.reply_text(await stats_text())


# ════════════════════════════════════════════════════════════════
#  سلة المحذوفات وسجل العمليات
# ════════════════════════════════════════════════════════════════

async def a_trash(update, context, args):
    entries = await catalog.trash_list()
    rows = []
    for i, e in enumerate(entries[:25]):
        icon = "📄" if e["type"] == "lesson" else "📁"
        d = datetime.fromtimestamp(e["at"], config.TZ).strftime("%m-%d")
        rows.append([(f"♻️ {d} {icon} {e['label']}"[:60], f"A:trr:{i}")])
    rows.append([("🛠️ اللوحة", "A:home")])
    await safe_edit(update.callback_query.message,
                    "🗑️ <b>سلة المحذوفات</b> (آخر 50)\nاضغط لاسترجاع العنصر:" if entries else
                    "🗑️ السلة فارغة.", kb(*rows))


async def a_trash_restore(update, context, args):
    res = await catalog.trash_restore(int(args[0]))
    await _audit(update, res)
    await update.callback_query.answer(res[:190], show_alert=True)
    await a_trash(update, context, [])


async def a_log(update, context, args):
    entries = await content.audit_list(25)
    lines = ["📜 <b>سجل العمليات</b> (آخر 25)\n"]
    for e in entries:
        d = datetime.fromtimestamp(e["t"], config.TZ).strftime("%m-%d %H:%M")
        lines.append(f"<code>{d}</code> {esc(e['name'][:15])}: {esc(e['a'][:80])}")
    if not entries:
        lines.append("لا عمليات بعد.")
    await safe_edit(update.callback_query.message, "\n".join(lines), kb([("🛠️ اللوحة", "A:home")]))


# ════════════════════════════════════════════════════════════════
#  النسخ الاحتياطي (المالك)
# ════════════════════════════════════════════════════════════════

async def a_backup(update, context, args):
    await safe_edit(update.callback_query.message,
                    "💾 <b>النسخ الاحتياطي</b>\n\n"
                    "• تُرسل نسخة تلقائية كل جمعة إلى مجموعة المشرفين.\n"
                    "• الاسترجاع يستبدل كل البيانات الحالية بمحتوى النسخة.",
                    kb([("📤 أنشئ نسخة الآن", "A:bkn")], [("📥 استرجاع من نسخة", "A:rs")],
                       [("🛠️ اللوحة", "A:home")]))


async def a_backup_now(update, context, args):
    await update.callback_query.answer("⏳ جاري التحضير...")
    bio, name, st = await backup.dump_file()
    await context.bot.send_document(update.effective_chat.id, bio, filename=name,
                                    caption=f"💾 نسخة احتياطية — {st['keys']} مفتاحاً، {st['size_kb']} KB")


async def a_restore(update, context, args):
    set_await(context, "a_restore")
    await safe_edit(update.callback_query.message,
                    "📥 أرسل ملف النسخة الاحتياطية (.json) الآن.\n⚠️ سيستبدل كل البيانات الحالية.",
                    _cancel_kb("A:bk"))


@on_await("a_restore", any_type=True, admin=True)
async def a_restore_input(update: Update, context, state):
    msg = update.effective_message
    if not is_owner(update.effective_user.id):
        return
    if not msg.document:
        set_await(context, "a_restore")
        return await msg.reply_text("⚠️ أرسل الملف نفسه (.json).")
    f = await msg.document.get_file()
    raw = await f.download_as_bytearray()
    try:
        d = json.loads(bytes(raw).decode("utf-8"))
    except Exception:
        return await msg.reply_text("⚠️ تعذّرت قراءة الملف.")
    err = backup.validate(d)
    if err:
        return await msg.reply_text(f"⚠️ {err}")
    context.user_data["restore"] = d
    await msg.reply_text(
        f"📥 نسخة بتاريخ <b>{esc(d.get('created', '?'))}</b> — {len(d['keys'])} مفتاحاً.\n\n"
        "⚠️ <b>تأكيد الاسترجاع؟</b> (يُنصح بأخذ نسخة من الحالي أولاً)",
        reply_markup=kb([("📤 خذ نسخة من الحالي أولاً", "A:bkn")],
                        [("✅ استرجع الآن", "A:rsok")], [("❌ إلغاء", "A:bk")]))


async def a_restore_ok(update, context, args):
    d = context.user_data.pop("restore", None)
    if not d:
        return await update.callback_query.answer("انتهت الصلاحية")
    await safe_edit(update.callback_query.message, "⏳ جاري الاسترجاع...")
    n = await backup.restore(d)
    await _audit(update, f"استرجع نسخة احتياطية ({n} مفتاحاً)")
    await safe_edit(update.callback_query.message, f"✅ تم الاسترجاع ({n} مفتاحاً).",
                    kb([("🛠️ اللوحة", "A:home")]))


# ════════════════════════════════════════════════════════════════
#  المشرفون (المالك)
# ════════════════════════════════════════════════════════════════

async def a_admins(update, context, args):
    extra = sorted(await users.extra_admins())
    rl = await users.roles()
    profs = await users.profiles_bulk(extra)
    rows = []
    for u in extra:
        name = users.display_name(profs.get(u, {}), str(u))[:16]
        role = rl.get(u, "admin")
        other = "content" if role == "admin" else "admin"
        rows.append([(f"{users.ROLES[role].split()[0]} {name}", f"A:adr:{u}:{other}"), ("🗑️", f"A:adx:{u}")])
    rows.append([("➕ إضافة مشرف", "A:ada")])
    rows.append([("🛠️ اللوحة", "A:home")])
    await safe_edit(update.callback_query.message,
                    "👥 <b>المشرفون والأدوار</b>\n\n"
                    "🛡️ <b>مشرف عام</b>: كل الصلاحيات ما عدا النسخ الاحتياطي وإدارة المشرفين.\n"
                    "📚 <b>مشرف محتوى</b>: الدروس، الكويز، الجداول، التقويم، القاموس فقط.\n\n"
                    "• أعضاء مجموعة المشرفين «مشرفون عامّون» تلقائياً.\n"
                    "• اضغط على اسم المشرف لتبديل دوره، و🗑️ لإزالته.", kb(*rows))


async def a_admin_role(update, context, args):
    uid, role = int(args[0]), args[1]
    if role not in users.ROLES:
        return
    await users.add_admin(uid)
    await users.set_role(uid, role)
    await _audit(update, f"جعل {uid} {users.ROLES[role]}")
    await update.callback_query.answer(f"✅ {users.ROLES[role]}")
    await a_admins(update, context, [])


async def a_admin_add(update, context, args):
    set_await(context, "a_admin_add")
    await safe_edit(update.callback_query.message,
                    "➕ أرسل <b>المعرّف الرقمي</b> للشخص، أو <b>أعد توجيه رسالة منه</b> هنا.\n"
                    "<i>(يجب أن يكون قد بدأ البوت من قبل)</i>", _cancel_kb("A:ad"))


@on_await("a_admin_add", any_type=True, admin=True)
async def a_admin_add_input(update: Update, context, state):
    msg = update.effective_message
    if not is_owner(update.effective_user.id):
        return
    uid = None
    origin = getattr(msg, "forward_origin", None)
    if origin is not None and getattr(origin, "sender_user", None):
        uid = origin.sender_user.id
    elif msg.text and msg.text.strip().lstrip("-").isdigit():
        uid = int(msg.text.strip())
    if not uid:
        set_await(context, "a_admin_add")
        return await msg.reply_text("⚠️ لم أتعرف على المعرّف (قد تكون خصوصية الحساب تمنع ذلك). أرسل الرقم مباشرة:")
    await users.add_admin(uid)
    await _audit(update, f"أضاف مشرفاً {uid}")
    await msg.reply_text(f"✅ أُضيف <code>{uid}</code>. ما دوره؟",
                         reply_markup=kb([("🛡️ مشرف عام", f"A:adr:{uid}:admin")],
                                         [("📚 مشرف محتوى", f"A:adr:{uid}:content")]))


async def a_admin_remove(update, context, args):
    await users.remove_admin(int(args[0]))
    from ..common import clear_member_cache
    clear_member_cache()
    await _audit(update, f"أزال المشرف {args[0]}")
    await a_admins(update, context, [])


# ════════════════════════════════════════════════════════════════
#  رسائل الطلاب المفتوحة
# ════════════════════════════════════════════════════════════════

def _msg_link(mid: int) -> str | None:
    s = str(config.ADMIN_CHAT_ID)
    if s.startswith("-100"):
        return f"https://t.me/c/{s[4:]}/{mid}"
    return None


async def a_tickets(update, context, args):
    import time as _t
    from telegram import InlineKeyboardButton as Btn
    tks = await content.tickets_open(30)
    rows = []
    now = _t.time()
    for h, ts in tks:
        t = await content.ticket_get(h) or {}
        age = int((now - ts) // 3600)
        age_s = f"{age // 24}ي" if age >= 24 else f"{age}س"
        label = f"🕐 {age_s} · {t.get('p', '…')}"[:48]
        link = _msg_link(h)
        rows.append([Btn(label, url=link) if link else (label, "noop"), ("✅", f"A:tkc:{h}")])
    rows.append([("🛠️ اللوحة", "A:home")])
    text = ("📩 <b>رسائل الطلاب المفتوحة</b> (الأقدم أولاً)\n"
            "اضغط على الرسالة للانتقال إليها في المجموعة، و✅ لإغلاقها دون رد." if tks else
            "📩 لا رسائل مفتوحة — كل الرسائل رُدّ عليها 🌟")
    await safe_edit(update.callback_query.message, text, kb(*rows))


async def a_ticket_close(update, context, args):
    from .student import close_ticket_header
    await close_ticket_header(context.bot, int(args[0]), update.effective_user.full_name or "", "أُغلقت")
    await a_tickets(update, context, [])


# ════════════════════════════════════════════════════════════════
#  الأسئلة الشائعة
# ════════════════════════════════════════════════════════════════

async def a_faq(update, context, args):
    page = int(args[0]) if args and args[0].isdigit() else 0
    items = await content.faq()
    rows = [[(f"🗑️ {it['q'][:45]}", f"A:fqx:{i}")] for i, it in enumerate(items)][page * 10:(page + 1) * 10]
    rows.append(pager_row("A:fq:", page, len(items), 10))
    rows.append([("➕ أسئلة", "A:fqa"), ("🛠️ اللوحة", "A:home")])
    await safe_edit(update.callback_query.message,
                    f"❓ <b>الأسئلة الشائعة</b> ({len(items)})\n"
                    "تظهر للطلاب في «المساعدة»، ويقترحها البوت تلقائياً قبل إرسال أي رسالة مشابهة لكم.\n"
                    "اضغط على سؤال لحذفه.", kb(*rows))


async def a_faq_add(update, context, args):
    set_await(context, "a_faq")
    await safe_edit(update.callback_query.message,
                    "➕ أرسل الأسئلة: <b>السطر الأول السؤال، وما بعده الجواب</b>، وافصل بين كل سؤال وآخر بسطر فارغ:\n\n"
                    "<code>متى تبدأ امتحانات السداسي الأول؟\nتبدأ يوم 12 جانفي حسب الرزنامة المعلّقة.\n\n"
                    "كيف أحصل على شهادة مدرسية؟\nمن مصلحة التمدرس بالكلية، بإحضار بطاقة الطالب.</code>",
                    _cancel_kb("A:fq:0"))


@on_await("a_faq", admin=True)
async def a_faq_input(update: Update, context, state):
    import re as _re
    pairs_ = []
    for block in _re.split(r"\n\s*\n", update.message.text.strip()):
        lines = [l.strip() for l in block.strip().split("\n") if l.strip()]
        if len(lines) >= 2:
            pairs_.append((lines[0][:150], "\n".join(lines[1:])[:1500]))
    if not pairs_:
        set_await(context, "a_faq")
        return await update.message.reply_text("⚠️ كل سؤال يحتاج سطرين على الأقل: السؤال ثم الجواب.")
    await content.faq_add_many(pairs_)
    await _audit(update, f"أضاف {len(pairs_)} سؤالاً شائعاً")
    await update.message.reply_text(f"✅ أُضيف {len(pairs_)} سؤالاً.", reply_markup=kb([("❓ الأسئلة الشائعة", "A:fq:0")]))


async def a_faq_delete(update, context, args):
    await content.faq_delete(int(args[0]))
    await update.callback_query.answer("🗑️ حُذف")
    await a_faq(update, context, ["0"])


# ════════════════════════════════════════════════════════════════
#  الردود الجاهزة
# ════════════════════════════════════════════════════════════════

async def a_canned(update, context, args):
    items = await content.canned()
    rows = [[(f"🗑️ {t[:45]}", f"A:crx:{i}")] for i, t in enumerate(items)]
    rows.append([("➕ ردود", "A:cra"), ("🛠️ اللوحة", "A:home")])
    await safe_edit(update.callback_query.message,
                    f"💬 <b>الردود الجاهزة</b> ({len(items)})\n"
                    "تظهر أول 6 منها أزراراً تحت كل رسالة طالب في المجموعة: ضغطة واحدة تُرسل الرد وتُغلق الرسالة.\n"
                    "اضغط على رد لحذفه.", kb(*rows))


async def a_canned_add(update, context, args):
    set_await(context, "a_canned")
    await safe_edit(update.callback_query.message,
                    "➕ أرسل الردود، وافصل بين كل رد وآخر بسطر فارغ:\n\n"
                    "<code>وصلت رسالتك، سنضيف الدرس قريباً بإذن الله.\n\n"
                    "الدرس موجود: افتح 📚 دروسي ثم المادة.\n\n"
                    "راجع أستاذ المادة في هذا الشأن.</code>", _cancel_kb("A:cr"))


@on_await("a_canned", admin=True)
async def a_canned_input(update: Update, context, state):
    import re as _re
    texts = [b.strip()[:500] for b in _re.split(r"\n\s*\n", update.message.text.strip()) if b.strip()]
    await content.canned_add(texts)
    await _audit(update, f"أضاف {len(texts)} رداً جاهزاً")
    await update.message.reply_text(f"✅ أُضيف {len(texts)} رداً.", reply_markup=kb([("💬 الردود الجاهزة", "A:cr")]))


async def a_canned_delete(update, context, args):
    await content.canned_delete(int(args[0]))
    await update.callback_query.answer("🗑️ حُذف")
    await a_canned(update, context, [])


# ════════════════════════════════════════════════════════════════

SUBS = {
    "home": a_home, "x": a_close,
    # الدروس
    "n": a_node, "add": a_add_node, "ren": a_rename, "up": a_move_up, "dn": a_move_down,
    "del": a_delete_node, "delok": a_delete_node_ok,
    "l": a_lesson, "lt": a_lesson_title, "lc": a_lesson_cat,
    "lu": lambda u, c, a: a_lesson_shift(u, c, a, -1), "ld": lambda u, c, a: a_lesson_shift(u, c, a, +1),
    "lm": a_lesson_move, "mvh": a_move_here, "mvx": a_move_cancel,
    "lx": a_lesson_delete, "lxok": a_lesson_delete_ok, "lxq": a_upload_quick_delete,
    "upl": a_upload_mode, "uc": a_upload_cat, "ud": a_upload_done, "nt": a_notify,
    # إعلان واستطلاع
    "b": a_broadcast, "bt": a_broadcast_target, "bgo": a_broadcast_go,
    "p": a_poll, "pn": a_poll_new, "pc": a_poll_close,
    # الكويز
    "q": a_quiz, "qv": a_quiz_view, "qx": a_quiz_delete, "qxok": a_quiz_delete_ok,
    "qa": a_quiz_add, "qc": a_quiz_correct, "qp": a_quiz_points, "qe": a_quiz_skip_explain,
    "qb": a_quiz_bulk_start, "qm": a_quiz_move, "qpk": a_quiz_pick_nav, "qss": a_quiz_pick_select,
    # جداول المحاضرات
    "tt": a_tt, "ttn": a_tt_nav, "tte": a_tt_edit, "ttx": a_tt_delete,
    # التقويم
    "c": a_cal, "cs": a_cal_section, "cd": a_cal_delete, "cn": a_cal_new,
    "ce": a_exam_new, "cey": a_exam_year, "cx": a_exam_delete,
    # القاموس
    "t": a_terms, "ta": a_term_add, "tx": a_term_delete,
    # أخرى
    "s": a_stats, "se": a_stats_empty, "tr": a_trash, "trr": a_trash_restore, "log": a_log,
    "bk": a_backup, "bkn": a_backup_now, "rs": a_restore, "rsok": a_restore_ok,
    "ad": a_admins, "ada": a_admin_add, "adx": a_admin_remove, "adr": a_admin_role,
    # المرحلة الخامسة
    "bsch": a_broadcast_schedule, "bsok": a_broadcast_schedule_ok, "bl": a_broadcast_list,
    "bsx": a_broadcast_cancel, "tk": a_tickets, "tkc": a_ticket_close,
    "fq": a_faq, "fqa": a_faq_add, "fqx": a_faq_delete,
    "cr": a_canned, "cra": a_canned_add, "crx": a_canned_delete,
}
OWNER_ONLY = {"bk", "bkn", "rs", "rsok", "ad", "ada", "adx", "adr"}

# ما يُسمح به لـ «مشرف المحتوى»
CONTENT_ALLOWED = {
    "home", "x",
    "n", "add", "ren", "up", "dn", "del", "delok", "l", "lt", "lc", "lu", "ld", "lm", "mvh", "mvx",
    "lx", "lxok", "lxq", "upl", "uc", "ud", "nt",
    "q", "qv", "qx", "qxok", "qa", "qc", "qp", "qe", "qb", "qm", "qpk", "qss",
    "tt", "ttn", "tte", "ttx", "t", "ta", "tx",
    "c", "cs", "cd", "cn", "ce", "cey", "cx",
    "gq", "gqa", "gqe", "aic",
}

ROUTES = {"A": route}

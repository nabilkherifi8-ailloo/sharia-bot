# ================================================================
#  handlers/__init__.py — تسجيل كل المعالجات وتوجيه الأزرار والرسائل
# ================================================================

import html
import logging
import traceback

from telegram import Update, BotCommand, BotCommandScopeAllPrivateChats
from telegram.constants import ChatMemberStatus
from telegram.error import BadRequest, NetworkError, TimedOut
from telegram.ext import (Application, CallbackQueryHandler, ChatMemberHandler, CommandHandler,
                          ContextTypes, MessageHandler, TypeHandler, filters)

from .. import config, users, catalog, migrate, library as library_data
from ..storage import store
from ..common import AWAIT_HANDLERS, get_await, clear_await, is_admin
from ..ui import esc, kb
from . import lessons, student, religious, ai, admin, ai_lesson, mutoon, mawarith, library

log = logging.getLogger(__name__)

ROUTES = {}
for mod in (student, lessons, religious, ai, admin, ai_lesson, mutoon, mawarith, library):
    ROUTES.update(mod.ROUTES)
admin.SUBS.update(ai_lesson.ADMIN_SUBS)
admin.SUBS.update(library.ADMIN_SUBS)
admin.CONTENT_ALLOWED.update(library.ADMIN_SUBS)


# ────────────────────────────────────────────────────────────────
#  تتبّع النشاط (يعمل قبل أي معالج آخر)
# ────────────────────────────────────────────────────────────────

async def track(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    chat = update.effective_chat
    if not u or u.is_bot or not chat:
        return
    await users.touch(u.id, u.full_name or "", private=(chat.type == "private"))


async def on_my_chat_member(update: Update, context):
    """حذف الطالب من قائمة الإرسال عندما يوقف البوت."""
    m = update.my_chat_member
    if m and m.chat.type == "private":
        if m.new_chat_member.status in (ChatMemberStatus.BANNED, ChatMemberStatus.LEFT):
            await users.remove_users([m.chat.id])
        elif m.new_chat_member.status == ChatMemberStatus.MEMBER:
            await users.add_user(m.chat.id)


# ────────────────────────────────────────────────────────────────
#  الأزرار
# ────────────────────────────────────────────────────────────────

async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    data = q.data or ""
    parts = data.split(":")
    fn = ROUTES.get(parts[0])
    if not fn:
        try:
            await q.answer("⚠️ زر قديم — اضغط /start", show_alert=False)
        except Exception:
            pass
        return
    try:
        await fn(update, context, parts[1:])
    finally:
        try:
            await q.answer()
        except Exception:
            pass


# ────────────────────────────────────────────────────────────────
#  رسائل الخاص
# ────────────────────────────────────────────────────────────────

async def on_private_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if not msg:
        return
    uid = update.effective_user.id
    state = get_await(context)

    if state:
        fn = AWAIT_HANDLERS.get(state["k"])
        if fn:
            if getattr(fn, "admin_only", False) and not await is_admin(uid, context.bot):
                clear_await(context)
                return
            if not getattr(fn, "any_type", False) and not msg.text:
                return await msg.reply_text("✍️ أرسل نصاً من فضلك، أو اضغط إلغاء.")
            clear_await(context)
            await catalog.load()
            await library_data.load()
            return await fn(update, context, state)
        clear_await(context)

    if context.user_data.get("upl") and await is_admin(uid, context.bot):
        await catalog.load()
        if await admin.handle_upload(update, context):
            return

    if context.user_data.get("lupl") and await is_admin(uid, context.bot):
        if await library.handle_upload(update, context):
            return

    if msg.document and await is_admin(uid, context.bot):
        return await msg.reply_text(
            "📎 لإضافة هذا الملف كدرس: /admin ← 📚 إدارة الدروس ← اختر المادة ← 📥 رفع دروس هنا، "
            "ثم أعد إرسال الملف.")

    await student.free_message(update, context)


# ────────────────────────────────────────────────────────────────
#  أوامر عامة
# ────────────────────────────────────────────────────────────────

async def cmd_ping(update: Update, context):
    import time
    t0 = time.perf_counter()
    try:
        await store.raw("PING")
        db = f"✅ {store.backend_name} ({int((time.perf_counter() - t0) * 1000)}ms)"
    except Exception as e:
        db = f"❌ {esc(str(e)[:100])}"
    text = f"🏓 البوت يعمل ✅\n💾 التخزين: {db}"
    if store.backend_name == "Memory" and await is_admin(update.effective_user.id, context.bot):
        text += "\n\n⚠️ Upstash غير مضبوط — البيانات مؤقتة!"
    await update.message.reply_text(text)


# ────────────────────────────────────────────────────────────────
#  معالج الأخطاء
# ────────────────────────────────────────────────────────────────

BENIGN = ("Query is too old", "query id is invalid", "Message is not modified",
          "message to edit not found", "MESSAGE_ID_INVALID")


async def on_error(update, context: ContextTypes.DEFAULT_TYPE):
    err = context.error
    s = str(err)
    # تنبيه: BadRequest فرع من NetworkError في المكتبة، لكنه خطأ حقيقي في طلبنا لا عطل شبكة
    transient = isinstance(err, (TimedOut, NetworkError)) and not isinstance(err, BadRequest)
    if any(b.lower() in s.lower() for b in BENIGN) or transient:
        log.info("benign error: %s", s)
        return
    log.error("unhandled error", exc_info=err)
    tb = "".join(traceback.format_exception(type(err), err, err.__traceback__))[-1500:]
    where = ""
    if isinstance(update, Update):
        if update.callback_query:
            where = f"زر: {update.callback_query.data}"
        elif update.effective_message and update.effective_message.text:
            where = f"رسالة: {update.effective_message.text[:80]}"
        try:
            if update.effective_chat and update.effective_chat.type == "private":
                await context.bot.send_message(update.effective_chat.id,
                                               "⚠️ حدث خطأ غير متوقع، أُبلغ المشرفون. جرّب مرة أخرى.",
                                               reply_markup=kb([("🏠 الرئيسية", "home")]))
        except Exception:
            pass
    try:
        await context.bot.send_message(
            config.ADMIN_CHAT_ID,
            f"⚠️ <b>خطأ في البوت</b>\n{esc(where)}\n<pre>{html.escape(tb)}</pre>")
    except Exception:
        pass


# ────────────────────────────────────────────────────────────────
#  التسجيل
# ────────────────────────────────────────────────────────────────

def register(app: Application):
    app.add_handler(TypeHandler(Update, track), group=-1)
    app.add_handler(ChatMemberHandler(on_my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER))

    private = filters.ChatType.PRIVATE
    app.add_handler(CommandHandler("start", student.cmd_start))
    app.add_handler(CommandHandler(["menu", "home", "refresh"], student.cmd_home, filters=private))
    app.add_handler(CommandHandler("help", student.cmd_help, filters=private))
    app.add_handler(CommandHandler("search", lessons.cmd_search, filters=private))
    app.add_handler(CommandHandler("ai", ai.cmd_ai, filters=private))
    app.add_handler(CommandHandler("ping", cmd_ping))
    app.add_handler(CommandHandler(["dbcheck"], cmd_ping))
    app.add_handler(CommandHandler("admin", admin.cmd_admin))
    app.add_handler(CommandHandler("adminhelp", admin.cmd_adminhelp))
    app.add_handler(CommandHandler("stats", admin.cmd_stats))

    app.add_handler(CallbackQueryHandler(on_callback))

    app.add_handler(MessageHandler(filters.Chat(config.ADMIN_CHAT_ID) & filters.REPLY & ~filters.COMMAND,
                                   student.admin_group_reply))
    app.add_handler(MessageHandler(private & ~filters.COMMAND & ~filters.StatusUpdate.ALL,
                                   on_private_message))
    app.add_error_handler(on_error)


async def post_init(app: Application):
    """عند الإقلاع: فحص التخزين، الترحيل، تحميل الكتالوج، الجدولة، قائمة الأوامر."""
    from .. import jobs
    try:
        await store.raw("PING")
        log.info("storage OK: %s", store.backend_name)
    except Exception as e:
        log.error("storage unreachable: %s", e)

    try:
        report = await migrate.run()
        if report:
            await app.bot.send_message(config.ADMIN_CHAT_ID,
                                       "✅ <b>تم ترحيل البيانات إلى النسخة الجديدة</b>\n\n" + esc(report) +
                                       "\n\n<i>البيانات القديمة لم تُمسّ (احتياطاً).</i>")
    except Exception as e:
        log.exception("migration failed")
        try:
            await app.bot.send_message(config.ADMIN_CHAT_ID, f"❌ فشل الترحيل: {esc(str(e)[:500])}")
        except Exception:
            pass

    await catalog.load(force=True)
    await library_data.load(force=True)
    jobs.schedule(app)
    try:
        await app.bot.set_my_commands([
            BotCommand("start", "🏠 الرئيسية"),
            BotCommand("search", "🔍 البحث في الدروس"),
            BotCommand("ai", "🤖 المساعد الذكي"),
            BotCommand("help", "❓ المساعدة"),
        ], scope=BotCommandScopeAllPrivateChats())
    except Exception as e:
        log.warning("set_my_commands: %s", e)
    log.info("✅ البوت جاهز")

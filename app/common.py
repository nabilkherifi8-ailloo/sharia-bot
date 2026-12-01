# ================================================================
#  common.py — الصلاحيات، حالة انتظار الإدخال، الشاشة الرئيسية
# ================================================================

import time
import logging

from telegram import Update
from telegram.ext import ContextTypes

from . import config, users, catalog, content
from .ui import esc, kb

log = logging.getLogger(__name__)

# ────────────────────────────────────────────────────────────────
#  الصلاحيات
#  • المالك (OWNER_IDS): كل شيء.
#  • المشرفون المضافون من اللوحة.
#  • أعضاء مجموعة المشرفين (كما في النسخة السابقة) — يُتحقق مرة كل 10 دقائق.
# ────────────────────────────────────────────────────────────────

_member_cache: dict[int, tuple[bool, float]] = {}


def is_owner(uid: int) -> bool:
    return uid in config.OWNER_IDS


async def is_admin(uid: int, bot=None) -> bool:
    if is_owner(uid) or uid in await users.extra_admins():
        return True
    if bot is None:
        return False
    cached = _member_cache.get(uid)
    if cached and time.time() - cached[1] < 600:
        return cached[0]
    ok = False
    try:
        m = await bot.get_chat_member(config.ADMIN_CHAT_ID, uid)
        ok = m.status in ("creator", "administrator", "member")
    except Exception:
        ok = False
    _member_cache[uid] = (ok, time.time())
    return ok


async def role_of(uid: int, bot=None) -> str | None:
    """owner / admin / content / None."""
    if is_owner(uid):
        return "owner"
    if not await is_admin(uid, bot):
        return None
    return (await users.roles()).get(uid, "admin")


def clear_member_cache():
    _member_cache.clear()


# ────────────────────────────────────────────────────────────────
#  انتظار إدخال نصي/ملف من المستخدم
# ────────────────────────────────────────────────────────────────

AWAIT_HANDLERS: dict = {}


def on_await(kind: str, any_type: bool = False, admin: bool = False):
    """مزخرف لتسجيل دالة تعالج الإدخال المنتظر من نوع معيّن.
    any_type: تقبل أي رسالة (ملف، صورة...) لا النص فقط.
    admin: لا تُنفَّذ إلا لمشرف."""
    def deco(fn):
        fn.any_type = any_type
        fn.admin_only = admin
        AWAIT_HANDLERS[kind] = fn
        return fn
    return deco


def set_await(context: ContextTypes.DEFAULT_TYPE, await_kind: str, /, **data):
    context.user_data["await"] = {**data, "k": await_kind}


def get_await(context):
    return context.user_data.get("await")


def clear_await(context):
    context.user_data.pop("await", None)


# ────────────────────────────────────────────────────────────────
#  الشاشة الرئيسية المخصّصة
# ────────────────────────────────────────────────────────────────

WELCOME = (
    "السلام عليكم ورحمة الله وبركاته 🌿\n"
    "<b>البوت المساعد لطالب الشريعة</b>\n"
    "جامعة البشير الإبراهيمي 🕌"
)


async def home_view(uid: int):
    await catalog.load()
    prof = await users.profile(uid)
    name = prof.get("name") or prof.get("tg_name")
    if name:
        lines = [f"السلام عليكم يا <b>{esc(name)}</b> 🌿",
                 "<b>البوت المساعد لطالب الشريعة</b> — جامعة البشير الإبراهيمي 🕌", ""]
    else:
        lines = [WELCOME, ""]

    year_id, spec_id = prof.get("year"), prof.get("spec")
    my_node = spec_id if catalog.node(spec_id) else (year_id if catalog.node(year_id) else None)
    if my_node:
        lines.append(f"🎓 {esc(catalog.path_text(my_node))}")

    new_count = sum(1 for l in catalog.recent_lessons(200, under=my_node) if catalog.is_new(l))
    if new_count:
        lines.append(f"🆕 دروس جديدة هذين الأسبوعين: <b>{new_count}</b>")

    exams = await content.upcoming_exams(year_id if catalog.node(year_id) else None)
    if exams:
        e = exams[0]
        when = "اليوم" if e["days"] == 0 else ("غداً" if e["days"] == 1 else f"بعد {e['days']} يوماً")
        lines.append(f"⏳ أقرب امتحان: <b>{esc(e['title'])}</b> — {when}")

    due, _ = await users.review_counts(uid)
    if due:
        lines.append(f"🔁 لديك <b>{due}</b> سؤالاً للمراجعة")
    streak = users.current_streak(prof)
    if streak and prof.get("streak_day") != users.today():
        lines.append(f"🔥 سلسلتك <b>{streak}</b> يوماً — أجب عن سؤال اليوم لتحافظ عليها")
    _, tt = await content.timetable_for([prof.get("spec"), prof.get("year")])
    today_lect = [e for e in tt if e["day"] == content.today_index()]
    if today_lect:
        lines.append(f"📅 محاضرات اليوم: <b>{len(today_lect)}</b> — أولها {today_lect[0]['start']}")

    qr = users.quran_status(prof)
    if qr["goal"] and not qr["done_today"]:
        lines.append(f"📖 وردك اليوم: {qr['goal']} صفحة — لم تسجّله بعد")

    lines.append(f"📚 إجمالي الدروس: {catalog.count_lessons()}")

    rows = []
    if my_node:
        rows.append([("📚 دروسي", f"N:{my_node}"), ("🗂️ كل الدروس", "N:root")])
    else:
        rows.append([("📚 الدروس", "N:root"), ("🎓 حدّد سنتك", "ON:start")])
    rows += [
        [("🔍 بحث", "S:ask"), ("🆕 الجديد", "NEW:0")],
        [("⭐ المفضلة", "FAV:0"), ("🕘 آخر ما فتحت", "REC:0")],
        [("📝 الاختبارات", "Q:menu"), ("🏆 الترتيب", "P:board:w")],
        [("🤖 المساعد الذكي", "AI:start")],
        [("🕌 مواقيت الصلاة", "PR:show"), ("📿 الأذكار", "AZ:menu")],
        [("📖 وردي من القرآن", "QR:show"), ("🤲 آية ودعاء اليوم", "AY")],
        [("📅 جدول المحاضرات", "TT:t"), ("🗓️ التقويم", "C:home")],
        [("🗒️ ملاحظاتي", "NT:0"), ("📚 القاموس", "T:0")],
        [("⚙️ ملفي وإعداداتي", "PF:show"), ("💬 راسل المشرفين", "MSG:ask")],
        [("❓ مساعدة والأسئلة الشائعة", "H")],
    ]
    return "\n".join(l for l in lines if l is not None), kb(*rows)


def is_private(update: Update) -> bool:
    return bool(update.effective_chat and update.effective_chat.type == "private")

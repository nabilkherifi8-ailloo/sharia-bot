# ================================================================
#  ui.py — أدوات العرض المشتركة
# ================================================================

import re
import html
import logging

from telegram import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Kb, Message
from telegram.error import BadRequest

log = logging.getLogger(__name__)

TG_LIMIT = 4000


def esc(s) -> str:
    """تهريب أي نص يكتبه المستخدم قبل وضعه داخل رسالة HTML."""
    return html.escape(str(s if s is not None else ""), quote=False)


def kb(*rows) -> Kb:
    """بناء لوحة أزرار: كل صف قائمة من (نص, callback) أو Btn جاهز."""
    out = []
    for row in rows:
        if not row:
            continue
        if isinstance(row, (Btn, tuple)):
            row = [row]
        out.append([b if isinstance(b, Btn) else Btn(b[0], callback_data=b[1]) for b in row])
    return Kb(out)


def home_row():
    return [("🏠 الرئيسية", "home")]


def back_home(target: str) -> Kb:
    return kb([("⬅️ رجوع", target), ("🏠 الرئيسية", "home")])


def pairs(buttons, per_row=2):
    """تقسيم قائمة أزرار إلى صفوف."""
    return [buttons[i:i + per_row] for i in range(0, len(buttons), per_row)]


def pager_row(prefix: str, page: int, total_items: int, size: int, suffix: str = ""):
    """صف التنقل بين الصفحات: callback = prefix + رقم الصفحة + suffix."""
    pages = max(1, (total_items + size - 1) // size)
    if pages <= 1:
        return []
    row = []
    if page > 0:
        row.append(("◀️ السابق", f"{prefix}{page - 1}{suffix}"))
    row.append((f"{page + 1}/{pages}", "noop"))
    if page < pages - 1:
        row.append(("التالي ▶️", f"{prefix}{page + 1}{suffix}"))
    return row


def cb_fits(data: str) -> bool:
    """تيليغرام يرفض callback_data أطول من 64 بايت."""
    return len(data.encode("utf-8")) <= 64


# ────────────────────────────────────────────────────────────────
#  تطبيع النص العربي (للبحث)
# ────────────────────────────────────────────────────────────────

_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")


def normalize_ar(s: str) -> str:
    s = _DIACRITICS.sub("", s or "")
    s = re.sub("[إأآٱ]", "ا", s)
    s = s.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    s = re.sub(r"[^\w\s]", " ", s)
    return " ".join(s.lower().split())


# ────────────────────────────────────────────────────────────────
#  تحويل Markdown البسيط (من Gemini) إلى HTML آمن
# ────────────────────────────────────────────────────────────────

def md_to_html(text: str) -> str:
    t = esc(text)
    t = re.sub(r"```(?:\w+)?\n?(.*?)```", lambda m: f"<pre>{m.group(1)}</pre>", t, flags=re.S)
    t = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", t)
    t = re.sub(r"^#{1,6}\s*(.+)$", r"<b>\1</b>", t, flags=re.M)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t, flags=re.S)
    t = re.sub(r"__(.+?)__", r"<b>\1</b>", t, flags=re.S)
    t = re.sub(r"(?<![\w*])\*(?!\s)([^*\n]+?)\*(?![\w*])", r"<i>\1</i>", t)
    t = re.sub(r"^\s*[\*\-]\s+", "• ", t, flags=re.M)
    return t


def split_text(text: str, limit: int = TG_LIMIT) -> list[str]:
    """تقسيم نص طويل على حدود الأسطر دون كسر وسوم HTML المفتوحة."""
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            if cur:
                parts.append(cur); cur = ""
            parts.append(line[:limit]); line = line[limit:]
        if len(cur) + len(line) + 1 > limit:
            parts.append(cur); cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        parts.append(cur)
    return [_balance_tags(p) for p in parts]


def _balance_tags(chunk: str) -> str:
    """حذف وسوم الإغلاق اليتيمة وإغلاق الوسوم المفتوحة في نهاية الجزء."""
    stack, out, pos = [], [], 0
    for m in re.finditer(r"<(/?)(b|i|code|pre|u|s)>", chunk):
        out.append(chunk[pos:m.start()]); pos = m.end()
        closing, tag = m.group(1), m.group(2)
        if closing:
            if tag in stack:
                while stack:
                    t = stack.pop(); out.append(f"</{t}>")
                    if t == tag:
                        break
        else:
            stack.append(tag); out.append(m.group(0))
    out.append(chunk[pos:])
    out += [f"</{t}>" for t in reversed(stack)]
    return "".join(out)


async def safe_edit(msg: Message, text: str, reply_markup=None, **kw):
    """تعديل الرسالة، مع تجاهل خطأ (لم يتغيّر شيء)، والرجوع لرسالة جديدة
    إن تعذّر التعديل (رسالة ملف مثلاً)."""
    try:
        return await msg.edit_text(text, reply_markup=reply_markup,
                                   disable_web_page_preview=True, **kw)
    except BadRequest as e:
        s = str(e)
        if "not modified" in s:
            return msg
        if "no text in the message" in s or "message to edit not found" in s \
                or "can't be edited" in s:
            return await msg.reply_text(text, reply_markup=reply_markup,
                                        disable_web_page_preview=True, **kw)
        raise


async def send_long(bot, chat_id, text: str, reply_markup=None):
    chunks = split_text(text)
    last = None
    for i, c in enumerate(chunks):
        last = await bot.send_message(
            chat_id, c, disable_web_page_preview=True,
            reply_markup=reply_markup if i == len(chunks) - 1 else None,
        )
    return last


def progress_bar(pct: int, width: int = 10) -> str:
    n = max(0, min(width, round(pct * width / 100)))
    return "█" * n + "░" * (width - n)

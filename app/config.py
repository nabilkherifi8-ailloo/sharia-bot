# ================================================================
#  config.py — الإعدادات العامة
# ================================================================

import os
import hashlib
from zoneinfo import ZoneInfo


def clean_env(name: str, default: str = "") -> str:
    """قراءة متغير بيئة مع إزالة المسافات وعلامات الاقتباس المحيطة
    (خطأ شائع عند نسخ القيم من لوحات مثل Upstash)."""
    v = "".join(str(os.environ.get(name, default) or "").strip().split())
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        v = v[1:-1]
    return v


BOT_TOKEN = clean_env("BOT_TOKEN")

# مجموعة المشرفين: تصلها رسائل الطلاب والأخطاء والنسخ الاحتياطية
ADMIN_CHAT_ID = int(clean_env("ADMIN_CHAT_ID", "-1003784231419"))

# المالك: صلاحيات كاملة (النسخ الاحتياطي، إدارة المشرفين...)
OWNER_IDS = {int(x) for x in clean_env("OWNER_IDS", "1490829295").split(",") if x}

UPSTASH_URL = clean_env("UPSTASH_REDIS_REST_URL").rstrip("/")
UPSTASH_TOKEN = clean_env("UPSTASH_REDIS_REST_TOKEN")

GEMINI_API_KEY = clean_env("GEMINI_API_KEY")
GEMINI_MODEL = clean_env("GEMINI_MODEL", "gemini-2.5-flash")
AI_DAILY_LIMIT = int(clean_env("AI_DAILY_LIMIT", "25"))

TZ = ZoneInfo("Africa/Algiers")

# كلمة سر الـ Webhook: تُشتق من التوكن تلقائياً إن لم تُضبط يدوياً،
# فلا حاجة لإضافة متغير جديد في Render.
WEBHOOK_SECRET = clean_env("WEBHOOK_SECRET") or (
    hashlib.sha256(f"webhook:{BOT_TOKEN}".encode()).hexdigest()[:48] if BOT_TOKEN else ""
)

# بادئة مفاتيح Redis للنسخة الجديدة (المفاتيح القديمة تبقى كما هي للأمان)
KEY_PREFIX = "sb:"

# مدة اعتبار الدرس "جديداً" بالأيام
NEW_DAYS = 14

# عدد العناصر في كل صفحة
PAGE_SIZE = 10

# ================================================================
#  bot.py — نقطة الدخول: بناء تطبيق البوت
#  ─────────────────────────────────────────────────────────────
#  الكود الفعلي في مجلد app/ مقسّم إلى وحدات:
#    app/storage.py      التخزين (Upstash Redis — async)
#    app/catalog.py      شجرة الدروس بمعرّفات ثابتة
#    app/users.py        الطلاب، الإعدادات، النقاط، المفضلة
#    app/content.py      الكويز، القاموس، التقويم، الاستطلاع
#    app/handlers/       معالجات الطلاب والمشرفين
#    app/jobs.py         الرسائل اليومية والتذكيرات والنسخ الاحتياطي
#    app/migrate.py      ترحيل البيانات من النسخة القديمة (تلقائي)
#
#  التشغيل محلياً (Polling):   python bot.py
#  التشغيل على Render (Webhook): python render_webhook.py
# ================================================================

import logging

from telegram.constants import ParseMode
from telegram.ext import Application, Defaults

from app import config
from app.handlers import register, post_init
from app.storage import store

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("apscheduler").setLevel(logging.WARNING)


async def _post_shutdown(app: Application):
    await store.close()


def build_app(**builder_kwargs) -> Application:
    if not config.BOT_TOKEN:
        raise RuntimeError("❌ BOT_TOKEN غير موجود في متغيرات البيئة.")
    builder = (
        Application.builder()
        .token(config.BOT_TOKEN)
        .defaults(Defaults(parse_mode=ParseMode.HTML, tzinfo=config.TZ))
        .concurrent_updates(16)          # سؤال طويل للمساعد لا يوقف بقية الطلاب
        .post_init(post_init)
        .post_shutdown(_post_shutdown)
    )
    for k, v in builder_kwargs.items():
        builder = getattr(builder, k)(v)
    app = builder.build()
    register(app)
    return app


if __name__ == "__main__":
    build_app().run_polling(allowed_updates=["message", "callback_query", "my_chat_member"])

# ================================================================
#  render_webhook.py — سيرفر Webhook لـ Render
#  ─────────────────────────────────────────────────────────────
#  • /telegram يقبل فقط الطلبات التي تحمل كلمة السر الصحيحة في
#    ترويسة X-Telegram-Bot-Api-Secret-Token (تيليغرام يرسلها تلقائياً)،
#    فلا يمكن لأحد إرسال تحديثات مزيّفة باسم المشرف.
#  • /health لخدمة UptimeRobot (تُبقي البوت مستيقظاً).
# ================================================================

import os
import hmac
import asyncio
import logging

import uvicorn
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse, Response
from starlette.routing import Route
from telegram import Update

from app import config
from app.handlers import post_init
from app.storage import store
from bot import build_app

log = logging.getLogger("webhook")
PORT = int(os.environ.get("PORT", "10000"))
ALLOWED_UPDATES = ["message", "callback_query", "my_chat_member"]


def get_public_url():
    manual = config.clean_env("PUBLIC_BASE_URL")
    ext_url = config.clean_env("RENDER_EXTERNAL_URL")
    hostname = config.clean_env("RENDER_EXTERNAL_HOSTNAME")
    base = manual or ext_url or (f"https://{hostname}" if hostname else "")
    if base and not base.startswith("http"):
        base = "https://" + base
    return base.rstrip("/")


ptb_app = build_app(updater=None)


async def webhook_handler(request):
    token = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not hmac.compare_digest(token, config.WEBHOOK_SECRET):
        return Response(status_code=403)
    try:
        data = await request.json()
        await ptb_app.update_queue.put(Update.de_json(data=data, bot=ptb_app.bot))
    except Exception as e:
        log.warning("webhook error: %s", e)
    return Response(status_code=200)


async def health_handler(_):
    return PlainTextResponse("OK ✅")


web_app = Starlette(routes=[
    Route("/telegram", webhook_handler, methods=["POST"]),
    Route("/health", health_handler, methods=["GET", "HEAD"]),
    Route("/", health_handler, methods=["GET", "HEAD"]),
])


async def main():
    base = get_public_url()
    if not base:
        raise RuntimeError("❌ تعذّر تحديد الرابط العام. أضف PUBLIC_BASE_URL أو تأكد من RENDER_EXTERNAL_HOSTNAME.")

    server = uvicorn.Server(uvicorn.Config(app=web_app, host="0.0.0.0", port=PORT,
                                           log_level="warning", use_colors=False))
    async with ptb_app:
        # post_init لا يُستدعى تلقائياً إلا مع run_polling/run_webhook
        await post_init(ptb_app)
        await ptb_app.start()
        wh = f"{base}/telegram"
        await ptb_app.bot.set_webhook(url=wh, allowed_updates=ALLOWED_UPDATES,
                                      secret_token=config.WEBHOOK_SECRET)
        log.info("🌐 Webhook: %s", wh)
        try:
            await server.serve()
        finally:
            await ptb_app.stop()
            await store.close()


if __name__ == "__main__":
    asyncio.run(main())

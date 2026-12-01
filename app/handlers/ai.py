# ================================================================
#  handlers/ai.py — المساعد الذكي (Google Gemini — مجاني)
# ================================================================

import logging

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes

from .. import config, users, ai_core
from ..storage import store
from ..common import set_await, on_await, is_admin
from ..ui import kb, md_to_html, safe_edit, send_long

log = logging.getLogger(__name__)

SYSTEM = """أنت مساعد علمي متخصص في العلوم الشرعية، تخدم طلاب كلية العلوم الإسلامية بجامعة البشير الإبراهيمي (برج بوعريريج، الجزائر).

المنهج:
- أجب بالعربية الفصحى، بأسلوب علمي منظّم يناسب طالباً جامعياً: ابدأ بالجواب مباشرة ثم التفصيل.
- في الفقه: اذكر قول المذهب المالكي أولاً (مذهب أهل البلد) ثم أقوال المذاهب الأخرى عند الخلاف مع أبرز الأدلة.
- عرّف المصطلحات لغةً واصطلاحاً عند الحاجة، واذكر أمثلة توضيحية.
- اعزُ الأقوال إلى أصحابها وكتبها المعتمدة متى عرفت ذلك يقيناً.

الأمانة العلمية (إلزامي):
- لا تذكر حديثاً إلا إن كنت متيقناً من لفظه، واذكر من أخرجه ودرجته إن عُرفت. إن لم تتيقن فقل: «ورد في معناه...» ولا تنسبه للنبي ﷺ.
- لا تخترع أسماء كتب أو أرقام صفحات أو أقوالاً لعلماء.
- إن لم تعرف الجواب فقل «لا أعلم» واقترح على الطالب مراجعة أستاذه أو المصادر المختصة.
- الآيات: اذكر اسم السورة ورقم الآية، ولا تكتب آية إلا بلفظها الصحيح.

الحدود:
- أنت مساعد تعليمي ولست مفتياً: في النوازل الشخصية (طلاق، مواريث معيّنة، معاملات خاصة) بيّن الحكم العام ثم انصح بسؤال أهل الفتوى.
- إن كان السؤال خارج العلوم الشرعية واللغة العربية والدراسة الجامعية، أجب باختصار وأعد الطالب لتخصصه بلطف.
- استعمل التنسيق البسيط فقط: **عريض** وقوائم بـ - ، واجعل الجواب في حدود 350 كلمة ما لم يُطلب التوسع."""

HIST_TURNS = 6


async def call_gemini(history: list[dict]) -> str:
    try:
        return await ai_core.generate(history, system=SYSTEM)
    except ai_core.AIError as e:
        return str(e)


async def _quota_ok(uid: int, bot=None) -> tuple[bool, int]:
    """يستهلك سؤالاً من حصة الطالب اليومية (المشرفون بلا حد)."""
    if await is_admin(uid):
        return True, 0
    n = await store.incr(store.k("ai", users.today(), uid), ex=2 * 86400)
    return n <= config.AI_DAILY_LIMIT, n


QUOTA_MSG = f"⏳ بلغت الحد اليومي للمساعد ({config.AI_DAILY_LIMIT}). يتجدد غداً بإذن الله."


async def answer_question(update: Update, context: ContextTypes.DEFAULT_TYPE, question: str):
    uid = update.effective_user.id
    chat_id = update.effective_chat.id
    ok, n = await _quota_ok(uid, context.bot)
    if not ok:
        return await context.bot.send_message(
            chat_id, f"⏳ بلغت الحد اليومي ({config.AI_DAILY_LIMIT} سؤالاً). يتجدد غداً بإذن الله.",
            reply_markup=kb([("🏠 الرئيسية", "home")]))
    await context.bot.send_chat_action(chat_id, ChatAction.TYPING)
    hist = context.user_data.get("ai_hist", [])
    hist = hist + [{"role": "user", "parts": [{"text": question[:3000]}]}]
    answer = await call_gemini(hist)
    if not answer.startswith("⚠️"):
        hist.append({"role": "model", "parts": [{"text": answer}]})
        context.user_data["ai_hist"] = hist[-HIST_TURNS * 2:]
        try:
            await store.incr(store.k("aistat", users.today()), ex=40 * 86400)
        except Exception:
            pass
    set_await(context, "ai")
    body = (f"🤖 {md_to_html(answer)}\n\n"
            "──────────\n<i>⚠️ إجابة استرشادية؛ تحقّق من المصادر، وللفتوى الشخصية ارجع لأهل العلم.\n"
            "✍️ اكتب سؤالاً متابِعاً مباشرة.</i>")
    await send_long(context.bot, chat_id, body, reply_markup=kb(
        [("🆕 موضوع جديد", "AI:new"), ("🏠 الرئيسية", "home")]))


async def ai_menu(update: Update, context, args):
    q = update.callback_query
    if args and args[0] == "new":
        context.user_data.pop("ai_hist", None)
    set_await(context, "ai")
    await safe_edit(q.message,
                    "🤖 <b>المساعد الذكي</b>\n\n"
                    "اسألني في: الفقه وأصوله · الحديث وعلومه · التفسير وعلوم القرآن · العقيدة · "
                    "التاريخ الإسلامي · اللغة العربية · شرح المصطلحات.\n\n"
                    "أتذكّر سياق المحادثة، فيمكنك أن تسأل سؤالاً متابِعاً.\n\n"
                    "✍️ <b>اكتب سؤالك الآن:</b>",
                    kb([("🏠 الرئيسية", "home")]))


@on_await("ai")
async def ai_input(update: Update, context, state):
    await answer_question(update, context, update.message.text)


async def cmd_ai(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != "private":
        return
    if context.args:
        return await answer_question(update, context, " ".join(context.args))
    set_await(context, "ai")
    await update.message.reply_text("🤖 اكتب سؤالك:", reply_markup=kb([("🏠 الرئيسية", "home")]))


ROUTES = {"AI": ai_menu}

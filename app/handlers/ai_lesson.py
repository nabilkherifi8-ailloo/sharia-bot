# ================================================================
#  handlers/ai_lesson.py — المساعد الذكي داخل الدرس (المرحلة الرابعة)
#  ─────────────────────────────────────────────────────────────
#  📝 ملخص الدرس      — يُولَّد مرة واحدة ويُحفظ للجميع
#  ❓ اسأل عن الدرس   — إجابات من محتوى الملف نفسه مع الصفحات
#  🎯 اختبر فهمك     — أسئلة مولّدة من الدرس (تُحفظ وتُعاد للجميع)
#  🎧 استمع للملخص   — قراءة صوتية (تُحفظ في تيليغرام وتُعاد بلا تكلفة)
#  🧠 حلّل أخطائي    — تحليل نقاط الضعف من أسئلة المراجعة
#  🛠️ للمشرف: توليد أسئلة للبنك من درس + مراجعتها قبل الإضافة
# ================================================================

import io
import re
import random
import asyncio
import secrets
import logging

from telegram import Update
from telegram.constants import ChatAction

from .. import ai_core, catalog, users, content, config
from ..ai_core import AIError
from ..storage import store
from ..common import set_await, on_await
from ..ui import esc, kb, md_to_html, send_long, safe_edit
from .ai import _quota_ok, QUOTA_MSG

log = logging.getLogger(__name__)

TTS_DAILY_LIMIT = int(config.clean_env("TTS_DAILY_LIMIT", "15"))
QUIZ_N = 6

_locks: dict[str, asyncio.Lock] = {}


def _lock(key: str) -> asyncio.Lock:
    if key not in _locks:
        _locks[key] = asyncio.Lock()
    return _locks[key]


def K_SUM(lid): return store.k("aic", "sum", lid)
def K_QUIZ(lid): return store.k("aic", "quiz", lid)
def K_TTS(lid): return store.k("aic", "tts", lid)
def K_XQDONE(lid): return store.k("aic", "done", lid)


SUM_PROMPT = (
    "لخّص هذا الدرس لطالب جامعي في العلوم الشرعية تلخيصاً منظّماً للمراجعة:\n"
    "1) **الفكرة العامة** في سطرين.\n"
    "2) **العناصر الرئيسية** بعناوين قصيرة ونقاط.\n"
    "3) **التعريفات والمصطلحات** المهمة (لغةً واصطلاحاً إن وردت).\n"
    "4) **الأحكام والأدلة والأقوال** كما وردت في الدرس، منسوبة لأصحابها.\n"
    "5) **أسئلة متوقعة في الامتحان** (3 أسئلة).\n\n"
    "اعتمد على نص الدرس فقط ولا تضف معلومات من خارجه. اذكر رقم الصفحة بين قوسين (ص 3) عند الإمكان. "
    "في حدود 500 كلمة."
)

QA_SYSTEM = (
    "أنت مساعد تعليمي يجيب طالب العلوم الشرعية اعتماداً على ملف الدرس المرفق.\n"
    "- أجب من الدرس أولاً، واذكر رقم الصفحة بين قوسين (ص 5).\n"
    "- إن لم يكن الجواب في الدرس فقل ذلك صراحة، ثم أجب باختصار من معرفتك العامة مع التنبيه «(من خارج الدرس)».\n"
    "- لا تنسب للدرس ما ليس فيه، ولا تختلق أحاديث أو أقوالاً.\n"
    "- العربية الفصحى، بأسلوب واضح ومختصر (حتى 250 كلمة ما لم يُطلب التوسع). تنسيق بسيط: **عريض** وقوائم بـ -."
)


def QUIZ_PROMPT(n):
    return (
        f"أنشئ {n} أسئلة اختيار من متعدد من هذا الدرس فقط، لقياس فهم طالب جامعي:\n"
        "- لكل سؤال 4 خيارات، واحد فقط صحيح، والبقية خاطئة لكن معقولة.\n"
        "- answer: رقم الخيار الصحيح بدءاً من 0. نوّع موضعه بين الأسئلة.\n"
        "- explain: جملة قصيرة تبيّن سبب الصواب مع رقم الصفحة إن أمكن.\n"
        "- نوّع بين: التعريفات، الأحكام، الأدلة، التمييز بين المفاهيم.\n"
        "- لا تستعمل «كل ما سبق» أو «لا شيء مما سبق». الخيار لا يتجاوز 8 كلمات.\n"
        "- لا تأتِ بشيء من خارج الدرس."
    )


def _file_lesson(lid):
    les = catalog.lesson(lid)
    if not les or not les.get("file"):
        return None
    return les


def _title(les):
    return f"📄 <b>{esc(les['title'])}</b>"


async def _pdf_contents(bot, les, text_turns: list[dict]) -> list[dict]:
    """يضع ملف الدرس في أول رسالة من المحادثة."""
    data, mime = await ai_core.fetch_lesson_file(bot, les["file"])
    turns = [dict(t) for t in text_turns]
    first = turns[0]
    turns[0] = {"role": first.get("role", "user"),
                "parts": [ai_core.pdf_part(data, mime)] + list(first["parts"])}
    return turns


# ────────────────────────────────────────────────────────────────
#  القائمة
# ────────────────────────────────────────────────────────────────

def menu_kb(lid):
    return kb(
        [("📝 ملخص الدرس", f"X:s:{lid}"), ("❓ اسأل عن الدرس", f"X:q:{lid}")],
        [("🎯 اختبر فهمك", f"X:t:{lid}"), ("🎧 استمع للملخص", f"X:a:{lid}")],
        [("📂 دروس المادة", f"N:{catalog.lesson(lid)['subj']}"), ("🏠 الرئيسية", "home")],
    )


async def menu(update: Update, context, lid):
    les = _file_lesson(lid)
    if not les:
        return await update.callback_query.answer("المساعد متاح لملفات PDF فقط.", show_alert=True)
    has_sum = await store.exists(K_SUM(lid))
    await context.bot.send_message(
        update.effective_chat.id,
        f"🤖 <b>المساعد في هذا الدرس</b>\n{_title(les)}\n\n"
        "📝 <b>ملخص</b> منظّم للمراجعة" + (" (جاهز ⚡)" if has_sum else "") + "\n"
        "❓ <b>اسأل</b> أي سؤال وسأجيبك من الدرس نفسه مع الصفحة\n"
        "🎯 <b>اختبر فهمك</b> بأسئلة من الدرس\n"
        "🎧 <b>استمع</b> للملخص صوتياً",
        reply_markup=menu_kb(lid))


# ────────────────────────────────────────────────────────────────
#  الملخص
# ────────────────────────────────────────────────────────────────

async def get_summary(bot, les, uid) -> str:
    """من الذاكرة إن وُجد، وإلا يولَّد (ويُحسب من حصة الطالب)."""
    lid = les["id"]
    cached = await store.get(K_SUM(lid))
    if cached:
        return cached
    async with _lock(f"sum:{lid}"):
        cached = await store.get(K_SUM(lid))
        if cached:
            return cached
        ok, _ = await _quota_ok(uid)
        if not ok:
            raise AIError(QUOTA_MSG)
        contents = await _pdf_contents(bot, les, [{"role": "user", "parts": [{"text": SUM_PROMPT}]}])
        text = await ai_core.generate(contents, temperature=0.2, max_tokens=3000)
        await store.set(K_SUM(lid), text)
        return text


async def summary(update: Update, context, lid):
    q = update.callback_query
    les = _file_lesson(lid)
    if not les:
        return await q.answer("غير متاح لهذا الدرس.", show_alert=True)
    chat = update.effective_chat.id
    cached = await store.get(K_SUM(lid))
    wait = None
    if not cached:
        try:
            await q.answer("⏳ أقرأ الدرس...")
        except Exception:
            pass
        wait = await context.bot.send_message(chat, "⏳ أقرأ الدرس وأُعدّ الملخص... (قد يستغرق دقيقة)")
        await context.bot.send_chat_action(chat, ChatAction.TYPING)
    try:
        text = await get_summary(context.bot, les, update.effective_user.id)
    except AIError as e:
        return await _replace(context, chat, wait, str(e), kb([("🏠 الرئيسية", "home")]))
    body = (f"📝 <b>ملخص الدرس</b>\n{_title(les)}\n\n{md_to_html(text)}\n\n"
            "──────────\n<i>🤖 ملخص آلي من نص الدرس — راجع الأصل عند الشك.</i>")
    if wait:
        try:
            await wait.delete()
        except Exception:
            pass
    await send_long(context.bot, chat, body, reply_markup=kb(
        [("🎧 استمع", f"X:a:{lid}"), ("🎯 اختبر فهمك", f"X:t:{lid}")],
        [("❓ اسأل عن الدرس", f"X:q:{lid}"), ("🏠 الرئيسية", "home")]))


async def _replace(context, chat, wait, text, markup=None):
    if wait:
        try:
            return await wait.edit_text(text, reply_markup=markup)
        except Exception:
            pass
    return await context.bot.send_message(chat, text, reply_markup=markup)


# ────────────────────────────────────────────────────────────────
#  اسأل عن الدرس
# ────────────────────────────────────────────────────────────────

async def ask_mode(update: Update, context, lid):
    les = _file_lesson(lid)
    if not les:
        return await update.callback_query.answer("غير متاح لهذا الدرس.", show_alert=True)
    hist = context.user_data.get("xl")
    if not hist or hist.get("lid") != lid:
        context.user_data["xl"] = {"lid": lid, "hist": []}
    set_await(context, "ai_lesson", lid=lid)
    await context.bot.send_message(
        update.effective_chat.id,
        f"❓ <b>اسأل عن الدرس</b>\n{_title(les)}\n\n✍️ اكتب سؤالك الآن، وسأجيبك من الدرس نفسه.\n"
        "<i>يمكنك المتابعة بأسئلة متتالية.</i>",
        reply_markup=kb([("🏠 الرئيسية", "home")]))


@on_await("ai_lesson")
async def ask_input(update: Update, context, state):
    lid = state["lid"]
    les = _file_lesson(lid)
    msg = update.message
    if not les:
        return await msg.reply_text("⚠️ الدرس لم يعد موجوداً.")
    ok, _ = await _quota_ok(update.effective_user.id)
    if not ok:
        return await msg.reply_text(QUOTA_MSG, reply_markup=kb([("🏠 الرئيسية", "home")]))
    xl = context.user_data.get("xl")
    if not xl or xl.get("lid") != lid:
        xl = context.user_data["xl"] = {"lid": lid, "hist": []}
    turns = xl["hist"] + [{"role": "user", "parts": [{"text": msg.text[:2000]}]}]
    await context.bot.send_chat_action(msg.chat_id, ChatAction.TYPING)
    try:
        contents = await _pdf_contents(context.bot, les, turns)
        answer = await ai_core.generate(contents, system=QA_SYSTEM, temperature=0.2)
    except AIError as e:
        set_await(context, "ai_lesson", lid=lid)
        return await msg.reply_text(str(e), reply_markup=kb([("🏠 الرئيسية", "home")]))
    xl["hist"] = (turns + [{"role": "model", "parts": [{"text": answer}]}])[-8:]
    if xl["hist"] and xl["hist"][0]["role"] != "user":
        xl["hist"] = xl["hist"][1:]
    set_await(context, "ai_lesson", lid=lid)
    await send_long(context.bot, msg.chat_id,
                    f"🤖 {md_to_html(answer)}\n\n<i>✍️ اكتب سؤالاً آخر عن الدرس مباشرة.</i>",
                    reply_markup=kb([("📝 الملخص", f"X:s:{lid}"), ("🎯 اختبر فهمك", f"X:t:{lid}")],
                                    [("🏠 الرئيسية", "home")]))


# ────────────────────────────────────────────────────────────────
#  اختبر فهمك (أسئلة مولّدة من الدرس، تُحفظ وتُعاد للجميع)
# ────────────────────────────────────────────────────────────────

async def generate_questions(bot, les, n) -> list[dict]:
    contents = await _pdf_contents(bot, les, [{"role": "user", "parts": [{"text": QUIZ_PROMPT(n)}]}])
    raw = await ai_core.generate(contents, temperature=0.4, max_tokens=4000, schema=ai_core.QUIZ_SCHEMA)
    items = ai_core.clean_quiz(raw)
    if len(items) < 2:
        raise AIError("⚠️ لم ينجح توليد أسئلة كافية من هذا الدرس، حاول لاحقاً.")
    return items


async def get_lesson_quiz(bot, les, uid) -> list[dict]:
    lid = les["id"]
    cached = await store.get_json(K_QUIZ(lid))
    if cached:
        return cached
    async with _lock(f"quiz:{lid}"):
        cached = await store.get_json(K_QUIZ(lid))
        if cached:
            return cached
        ok, _ = await _quota_ok(uid)
        if not ok:
            raise AIError(QUOTA_MSG)
        items = await generate_questions(bot, les, QUIZ_N)
        await store.set_json(K_QUIZ(lid), items)
        return items


async def test_start(update: Update, context, lid):
    q = update.callback_query
    les = _file_lesson(lid)
    if not les:
        return await q.answer("غير متاح لهذا الدرس.", show_alert=True)
    chat = update.effective_chat.id
    wait = None
    if not await store.exists(K_QUIZ(lid)):
        try:
            await q.answer("⏳ أُعدّ الأسئلة...")
        except Exception:
            pass
        wait = await context.bot.send_message(chat, "⏳ أقرأ الدرس وأُعدّ أسئلة لاختبار فهمك...")
    try:
        items = await get_lesson_quiz(context.bot, les, update.effective_user.id)
    except AIError as e:
        return await _replace(context, chat, wait, str(e), kb([("🏠 الرئيسية", "home")]))
    first_time = not await store.sismember(K_XQDONE(lid), update.effective_user.id)
    order = list(range(len(items)))
    random.shuffle(order)
    context.user_data["xq"] = {"lid": lid, "order": order, "i": 0, "score": 0,
                               "tok": secrets.token_hex(3), "pts": first_time}
    if wait:
        try:
            await wait.delete()
        except Exception:
            pass
    msg = await context.bot.send_message(chat, "🎯 …")
    await _show_q(msg, context)


async def _show_q(msg, context):
    xq = context.user_data["xq"]
    items = await store.get_json(K_QUIZ(xq["lid"])) or []
    if xq["i"] >= len(xq["order"]) or not items:
        return await _finish(msg, context)
    it = items[xq["order"][xq["i"]]]
    perm = list(range(len(it["choices"])))
    random.shuffle(perm)
    rows = [[(it["choices"][c], f"X:qa:{xq['i']}:{c}:{xq['tok']}")] for c in perm]
    rows.append([("✖️ إنهاء", f"X:qx:{xq['tok']}")])
    await safe_edit(msg, f"🎯 <b>اختبر فهمك</b> — {xq['i'] + 1}/{len(xq['order'])}\n\n❓ <b>{esc(it['q'])}</b>",
                    kb(*rows))


async def test_answer(update: Update, context, args):
    q = update.callback_query
    xq = context.user_data.get("xq")
    i, choice, tok = int(args[0]), int(args[1]), args[2]
    if not xq or xq["tok"] != tok or xq["i"] != i:
        return await q.answer("⏳ انتهت صلاحية هذا السؤال.", show_alert=True)
    items = await store.get_json(K_QUIZ(xq["lid"])) or []
    it = items[xq["order"][i]]
    right = choice == it["answer"]
    xq["i"] += 1
    if right:
        xq["score"] += 1
    await users.record_answer(update.effective_user.id, right, 1 if (right and xq["pts"]) else 0)
    res = "✅ <b>صحيح!</b>" if right else f"❌ <b>خطأ.</b> الصحيح: <b>{esc(it['choices'][it['answer']])}</b>"
    if it.get("explain"):
        res += f"\n💡 {esc(it['explain'])}"
    last = xq["i"] >= len(xq["order"])
    await q.answer("✅" if right else "❌")
    await safe_edit(q.message, f"❓ {esc(it['q'])}\n\n{res}",
                    kb([("🏁 النتيجة" if last else "➡️ التالي", f"X:qn:{tok}")]))


async def test_next(update: Update, context, args):
    xq = context.user_data.get("xq")
    if not xq or xq["tok"] != args[0]:
        return await update.callback_query.answer("انتهت الصلاحية")
    await _show_q(update.callback_query.message, context)


async def test_quit(update: Update, context, args):
    xq = context.user_data.get("xq")
    if xq and xq["tok"] == args[0]:
        return await _finish(update.callback_query.message, context)


async def _finish(msg, context):
    xq = context.user_data.pop("xq", None)
    if not xq:
        return
    uid = msg.chat_id
    total = xq["i"] or 0
    score = xq["score"]
    await store.sadd(K_XQDONE(xq["lid"]), uid)
    pct = round(score * 100 / total) if total else 0
    verdict = ("🌟 ممتاز! فهمت الدرس جيداً." if pct >= 80 else
               "👍 جيد، راجع النقاط التي أخطأت فيها." if pct >= 50 else
               "📖 يُستحسن إعادة قراءة الدرس أو ملخصه ثم المحاولة مجدداً.")
    pts_note = f"\n⭐ +{score} نقطة" if xq["pts"] and score else ("\n<i>(النقاط تُحتسب في أول محاولة فقط)</i>" if not xq["pts"] else "")
    lid = xq["lid"]
    await safe_edit(msg, f"🏁 <b>النتيجة: {score}/{total}</b> ({pct}%)\n{verdict}{pts_note}",
                    kb([("🔁 أعد الاختبار", f"X:t:{lid}"), ("📝 الملخص", f"X:s:{lid}")],
                       [("❓ اسأل عن الدرس", f"X:q:{lid}"), ("🏠 الرئيسية", "home")]))


# ────────────────────────────────────────────────────────────────
#  استمع للملخص
# ────────────────────────────────────────────────────────────────

def _speech_text(md: str) -> str:
    t = re.sub(r"[*_#`>]", "", md)
    t = re.sub(r"\(ص\s*\d+[^)]*\)", "", t)
    t = re.sub(r"^\s*[-•]\s*", "", t, flags=re.M)
    t = re.sub(r"\n{2,}", "\n", t)
    return t.strip()[:3500]


async def audio(update: Update, context, lid):
    q = update.callback_query
    les = _file_lesson(lid)
    if not les:
        return await q.answer("غير متاح لهذا الدرس.", show_alert=True)
    chat = update.effective_chat.id
    cached = await store.get(K_TTS(lid))
    caption = f"🎧 ملخص: {esc(les['title'])}"
    if cached:
        kind, fid = cached.split(":", 1)
        try:
            if kind == "voice":
                return await context.bot.send_voice(chat, fid, caption=caption)
            return await context.bot.send_document(chat, fid, caption=caption)
        except Exception:
            await store.delete(K_TTS(lid))  # المعرّف لم يعد صالحاً — نولّد من جديد
    try:
        await q.answer("⏳ أُحضّر التسجيل...")
    except Exception:
        pass
    n = await store.incr(store.k("aistat", "tts", users.today()), ex=2 * 86400)
    if n > TTS_DAILY_LIMIT:
        return await context.bot.send_message(
            chat, "⏳ بلغ البوت حد التسجيلات الصوتية الجديدة لهذا اليوم. جرّب غداً، أو اقرأ الملخص النصي.",
            reply_markup=kb([("📝 الملخص", f"X:s:{lid}")]))
    wait = await context.bot.send_message(chat, "⏳ أُحضّر التسجيل الصوتي... (قد يستغرق دقيقة)")
    async with _lock(f"tts:{lid}"):
        try:
            text = await get_summary(context.bot, les, update.effective_user.id)
            await context.bot.send_chat_action(chat, ChatAction.RECORD_VOICE)
            data, fmt = await ai_core.tts(_speech_text(text))
        except AIError as e:
            return await _replace(context, chat, wait, str(e), kb([("📝 الملخص", f"X:s:{lid}")]))
        bio = io.BytesIO(data)
        if fmt == "ogg":
            bio.name = "summary.ogg"
            m = await context.bot.send_voice(chat, bio, caption=caption)
            await store.set(K_TTS(lid), f"voice:{m.voice.file_id}")
        else:
            bio.name = f"ملخص - {les['title'][:40]}.wav"
            m = await context.bot.send_document(chat, bio, caption=caption, filename=bio.name)
            await store.set(K_TTS(lid), f"doc:{m.document.file_id}")
    try:
        await wait.delete()
    except Exception:
        pass


# ────────────────────────────────────────────────────────────────
#  حلّل أخطائي
# ────────────────────────────────────────────────────────────────

ANALYSIS_PROMPT = (
    "هذه أسئلة أخطأ فيها طالب في كلية العلوم الشرعية، مع الجواب الصحيح لكل سؤال.\n"
    "حلّل أخطاءه تحليلاً تربوياً موجزاً:\n"
    "1) **الموضوعات** التي يظهر فيها الضعف (جمّع الأسئلة المتقاربة).\n"
    "2) **نوع الخطأ** الغالب: خلط بين مصطلحات؟ حفظ؟ فهم؟\n"
    "3) **خطة مذاكرة** عملية من 3-5 خطوات.\n"
    "4) **قاعدة أو ضابط** يساعده على التمييز في موضع الخلط.\n"
    "اكتب بالعربية الفصحى بلهجة مشجعة، في حدود 300 كلمة. تنسيق بسيط: **عريض** وقوائم بـ -.\n\n"
)


async def analyze(update: Update, context, args):
    q = update.callback_query
    uid = update.effective_user.id
    chat = update.effective_chat.id
    ids = [int(x) for x in await store.raw("ZRANGE", users.K_REVIEW(uid), 0, 29) or []]
    qs = [x for x in [await content.quiz_get(i) for i in ids] if x]
    if len(qs) < 2:
        return await q.answer("يلزم سؤالان خاطئان على الأقل في «مراجعة أخطائي» للتحليل.", show_alert=True)
    ok, _ = await _quota_ok(uid)
    if not ok:
        return await context.bot.send_message(chat, QUOTA_MSG)
    try:
        await q.answer("⏳ أحلّل...")
    except Exception:
        pass
    await catalog.load()
    lines = []
    for x in qs:
        subj = catalog.node(x.get("subj"))
        lines.append(f"- [{subj['name'] if subj else 'عام'}] {x['q']} ← الصحيح: {x['choices'][x['answer']]}")
    prof = await users.profile(uid)
    tot, right = int(prof.get("q_total") or 0), int(prof.get("q_right") or 0)
    stats = f"\nدقة الطالب العامة: {round(right * 100 / tot)}% في {tot} سؤالاً." if tot else ""
    wait = await context.bot.send_message(chat, "⏳ أحلّل أخطاءك...")
    try:
        text = await ai_core.generate([{"role": "user", "parts": [{"text": ANALYSIS_PROMPT + "\n".join(lines) + stats}]}],
                                      temperature=0.4)
    except AIError as e:
        return await _replace(context, chat, wait, str(e))
    try:
        await wait.delete()
    except Exception:
        pass
    await send_long(context.bot, chat, f"🧠 <b>تحليل أخطائك</b> ({len(qs)} سؤالاً)\n\n{md_to_html(text)}",
                    reply_markup=kb([("🔁 راجع أخطائي", "Q:go:r")], [("📝 الاختبارات", "Q:menu")]))


# ────────────────────────────────────────────────────────────────
#  للمشرف: توليد أسئلة للبنك من درس، وإعادة ضبط ذاكرة المساعد
# ────────────────────────────────────────────────────────────────

async def admin_generate(update: Update, context, args):
    q = update.callback_query
    lid = args[0]
    les = _file_lesson(lid)
    if not les:
        return await q.answer("التوليد متاح لملفات PDF فقط.", show_alert=True)
    try:
        await q.answer("⏳ جاري التوليد...")
    except Exception:
        pass
    chat = update.effective_chat.id
    wait = await context.bot.send_message(chat, "⏳ أقرأ الدرس وأولّد 10 أسئلة... (حتى دقيقة)")
    try:
        items = await generate_questions(context.bot, les, 10)
    except AIError as e:
        return await _replace(context, chat, wait, str(e), kb([("📄 الدرس", f"A:l:{lid}")]))
    context.user_data["genq"] = {"lid": lid, "items": items}
    lines = [f"🤖 <b>أسئلة مولّدة</b> من «{esc(les['title'])}» — راجعها قبل الإضافة:\n"]
    for n, it in enumerate(items, 1):
        lines.append(f"<b>{n}. {esc(it['q'])}</b>")
        lines += [f"   {'✅' if i == it['answer'] else '▫️'} {esc(c)}" for i, c in enumerate(it["choices"])]
        if it.get("explain"):
            lines.append(f"   💡 <i>{esc(it['explain'])}</i>")
    subj = catalog.node(les["subj"])
    lines.append(f"\nستُربط بمادة: <b>{esc(subj['name']) if subj else '—'}</b>")
    try:
        await wait.delete()
    except Exception:
        pass
    await send_long(context.bot, chat, "\n".join(lines), reply_markup=kb(
        [(f"✅ أضف الكل ({len(items)})", "A:gqa")],
        [("✏️ أضف مع التعديل", "A:gqe")],
        [("🔄 توليد جديد", f"A:gq:{lid}"), ("❌ إلغاء", f"A:l:{lid}")]))


def _to_bulk_text(items) -> str:
    out = []
    for it in items:
        block = [it["q"]] + [("+ " if i == it["answer"] else "- ") + c for i, c in enumerate(it["choices"])]
        if it.get("explain"):
            block.append("? " + it["explain"])
        out.append("\n".join(block))
    return "\n\n".join(out)


async def admin_generate_add(update: Update, context, args):
    g = context.user_data.pop("genq", None)
    if not g:
        return await update.callback_query.answer("انتهت الصلاحية")
    les = catalog.lesson(g["lid"])
    for it in g["items"]:
        if les:
            it["subj"] = les["subj"]
    n = await content.quiz_add_many(g["items"])
    await content.audit(update.effective_user.id, update.effective_user.full_name or "",
                        f"أضاف {n} سؤالاً مولّداً من «{les['title'] if les else g['lid']}»")
    await safe_edit(update.callback_query.message, f"✅ أُضيف {n} سؤالاً إلى البنك.",
                    kb([("📝 بنك الأسئلة", "A:q:0"), ("📄 الدرس", f"A:l:{g['lid']}")]))


async def admin_generate_edit(update: Update, context, args):
    """يرسل الأسئلة بصيغة الإضافة الجماعية لينسخها المشرف ويعدّلها ثم يرسلها."""
    g = context.user_data.pop("genq", None)
    if not g:
        return await update.callback_query.answer("انتهت الصلاحية")
    les = catalog.lesson(g["lid"])
    set_await(context, "a_quiz_bulk", subj=les["subj"] if les else None)
    await context.bot.send_message(update.effective_chat.id,
                                   "✏️ انسخ الأسئلة التالية، عدّل ما تشاء (احذف أو صحّح)، ثم أرسلها:")
    await send_long(context.bot, update.effective_chat.id, f"<code>{esc(_to_bulk_text(g['items']))}</code>")


async def admin_reset_cache(update: Update, context, args):
    lid = args[0]
    await store.delete(K_SUM(lid), K_QUIZ(lid), K_TTS(lid))
    await update.callback_query.answer("✅ مُسحت ذاكرة المساعد لهذا الدرس — ستُولَّد من جديد عند الطلب.",
                                       show_alert=True)


# ────────────────────────────────────────────────────────────────

async def route(update: Update, context, args):
    await catalog.load()
    sub = args[0] if args else ""
    rest = args[1:]
    if sub == "m":
        return await menu(update, context, rest[0])
    if sub == "s":
        return await summary(update, context, rest[0])
    if sub == "q":
        return await ask_mode(update, context, rest[0])
    if sub == "t":
        return await test_start(update, context, rest[0])
    if sub == "qa":
        return await test_answer(update, context, rest)
    if sub == "qn":
        return await test_next(update, context, rest)
    if sub == "qx":
        return await test_quit(update, context, rest)
    if sub == "a":
        return await audio(update, context, rest[0])
    if sub == "an":
        return await analyze(update, context, rest)


ROUTES = {"X": route}

# أدوات المشرف تمر عبر موجّه اللوحة (الذي يتحقق من الصلاحية)
ADMIN_SUBS = {"gq": admin_generate, "gqa": admin_generate_add, "gqe": admin_generate_edit,
              "aic": admin_reset_cache}

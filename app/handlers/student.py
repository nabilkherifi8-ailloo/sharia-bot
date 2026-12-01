# ================================================================
#  handlers/student.py — الترحيب، الرئيسية، الملف والإعدادات،
#  الملاحظات، التقويم، القاموس، مراسلة المشرفين، الاستطلاع
# ================================================================

import logging
from datetime import datetime

from telegram import Update
from telegram.error import BadRequest, Forbidden
from telegram.ext import ContextTypes

from .. import catalog, users, content, config
from ..content_data import WILAYAS
from ..common import set_await, clear_await, on_await, home_view
from ..ui import esc, kb, pairs, pager_row, safe_edit, normalize_ar
from . import lessons as lessons_h

log = logging.getLogger(__name__)


# ────────────────────────────────────────────────────────────────
#  /start والرئيسية
# ────────────────────────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != "private":
        return await update.message.reply_text("🌿 راسلني في الخاص لاستعمال البوت.")
    clear_await(context)
    uid = update.effective_user.id
    await users.add_user(uid)
    prof = await users.profile(uid)
    await catalog.load()
    # من حدّد سنته سابقاً (في النسخة القديمة مثلاً) لا يُعاد له الترحيب
    if not prof.get("onboarded") and not catalog.node(prof.get("year")) and catalog.children("root"):
        return await update.message.reply_text(*_onboard_year_view(first=True))
    text, markup = await home_view(uid)
    await update.message.reply_text(text, reply_markup=markup)


async def home(update: Update, context, args=None):
    clear_await(context)
    text, markup = await home_view(update.effective_user.id)
    q = update.callback_query
    await safe_edit(q.message, text, markup)


async def cmd_home(update: Update, context: ContextTypes.DEFAULT_TYPE):
    clear_await(context)
    text, markup = await home_view(update.effective_user.id)
    await update.effective_message.reply_text(text, reply_markup=markup)


HELP = (
    "❓ <b>دليل الاستخدام</b>\n\n"
    "📚 <b>دروسي</b> — دروس سنتك وتخصصك مباشرة (حدّدهما من ⚙️ ملفي)\n"
    "🔍 <b>بحث</b> — ابحث عن أي درس بالاسم، أو اكتب /search كلمة\n"
    "🆕 <b>الجديد</b> — ما أضيف في آخر أسبوعين\n"
    "⭐ <b>المفضلة</b> — اضغط ☆ تحت أي درس لحفظه\n"
    "📝 <b>الاختبارات</b> — أسئلة من سنتك أو حسب المادة، مع نقاط وإنجازات\n"
    "🔁 <b>مراجعة أخطائي</b> — ما أخطأت فيه يعود إليك بعد 1 ثم 3 ثم 7 ثم 16 يوماً حتى تتقنه\n"
    "🔥 <b>السلسلة</b> — أجب يومياً عن سؤال واحد على الأقل لتحافظ عليها\n"
    "🏆 <b>الترتيب</b> — تحدي الأسبوع (يبدأ كل أحد)، والكل، وسنتك\n"
    "📅 <b>جدول المحاضرات</b> — جدول تخصصك وتذكير صباحي بمحاضرات اليوم\n"
    "🤖 <b>المساعد الذكي</b> — اسأل في الفقه والأصول والحديث والتفسير\n"
    "📄 <b>داخل كل درس PDF</b> — زر 🤖: ملخص، اسأل عن الدرس، اختبر فهمك، استمع للملخص\n"
    "🧠 <b>حلّل أخطائي</b> — من قائمة الاختبارات: تحليل نقاط ضعفك وخطة مذاكرة\n"
    "🕌 <b>الصلاة</b> — مواقيت ولايتك (58 ولاية) وتنبيه اختياري قبل الأذان\n"
    "📿 <b>الأذكار</b> — أذكار الصباح والمساء كاملة ذكراً ذكراً بالعدّاد\n"
    "📖 <b>وردي من القرآن</b> — هدف يومي وتقدّم نحو الختمة\n"
    "🗓️ <b>التقويم</b> — الامتحانات والعطل مع العدّ التنازلي\n"
    "🗒️ <b>ملاحظاتي</b> — دفتر ملاحظات خاص بك\n"
    "💬 <b>راسل المشرفين</b> — سؤال أو اقتراح أو بلاغ\n\n"
    "🔔 يمكنك إيقاف أي رسالة يومية من: ⚙️ ملفي ← الإشعارات\n\n"
    "<b>أوامر سريعة:</b> /start · /search · /ai · /help"
)


async def help_view(update, context, args=None):
    await safe_edit(update.callback_query.message, HELP,
                    kb([("❓ الأسئلة الشائعة", "FAQ:0")], [("🏠 الرئيسية", "home")]))


async def cmd_help(update: Update, context):
    await update.message.reply_text(HELP, reply_markup=kb([("🏠 الرئيسية", "home")]))


async def noop(update, context, args=None):
    pass


# ────────────────────────────────────────────────────────────────
#  الترحيب الأولي: السنة ← التخصص ← الولاية
# ────────────────────────────────────────────────────────────────

def _onboard_year_view(first=False):
    years = catalog.children("root")
    rows = [[(y["name"], f"ON:y:{y['id']}")] for y in years]
    rows.append([("⏭️ تخطّ الآن", "ON:skip")])
    intro = (WELCOME_FIRST if first else "") + "🎓 <b>في أي سنة تدرس؟</b>"
    return intro, kb(*rows)


WELCOME_FIRST = (
    "السلام عليكم ورحمة الله 🌿\n"
    "أهلاً بك في <b>البوت المساعد لطالب الشريعة</b> — جامعة البشير الإبراهيمي 🕌\n\n"
    "لنجهّز البوت لك في 3 خطوات سريعة، لتصلك دروس سنتك مباشرة.\n\n"
)


def _wilaya_kb(prefix="ON:w:", skip="ON:done"):
    btns = [(f"{i + 1:02d} {w[0]}", f"{prefix}{i}") for i, w in enumerate(WILAYAS)]
    rows = pairs(btns, 3)
    rows.append([("⏭️ تخطّ", skip)])
    return kb(*rows)


async def onboard(update: Update, context, args):
    await catalog.load()
    q = update.callback_query
    uid = update.effective_user.id
    step = args[0] if args else "start"

    if step == "start":
        t, k = _onboard_year_view()
        return await safe_edit(q.message, t, k)

    if step == "y":
        nid = args[1]
        if not catalog.node(nid):
            return await q.answer("⚠️ غير موجود", show_alert=True)
        await users.set_profile(uid, year=nid, spec="")
        specs = catalog.children(nid)
        if len(specs) == 1:
            await users.set_profile(uid, spec=specs[0]["id"])
            return await _ask_wilaya(q, uid)
        if not specs:
            return await _ask_wilaya(q, uid)
        rows = [[(s["name"], f"ON:s:{s['id']}")] for s in specs]
        rows.append([("⬅️ رجوع", "ON:start")])
        return await safe_edit(q.message, f"🎓 <b>{esc(catalog.node(nid)['name'])}</b>\nما تخصصك؟",
                               kb(*rows))

    if step == "s":
        if catalog.node(args[1]):
            await users.set_profile(uid, spec=args[1])
        return await _ask_wilaya(q, uid)

    if step == "w":
        i = int(args[1])
        if 0 <= i < len(WILAYAS):
            await users.set_profile(uid, wilaya=i)
        step = "done"

    if step in ("done", "skip"):
        await users.set_profile(uid, onboarded=1)
        text, markup = await home_view(uid)
        if step != "skip":
            text = "✅ <b>تم! البوت جاهز لك.</b>\n\n" + text
        return await safe_edit(q.message, text, markup)


async def _ask_wilaya(q, uid):
    prof = await users.profile(uid)
    if prof.get("wilaya"):
        await users.set_profile(uid, onboarded=1)
        text, markup = await home_view(uid)
        return await safe_edit(q.message, "✅ تم الحفظ.\n\n" + text, markup)
    await safe_edit(q.message, "🕌 <b>اختر ولايتك</b> (لمواقيت الصلاة):", _wilaya_kb())


# ────────────────────────────────────────────────────────────────
#  الملف الشخصي والإعدادات
# ────────────────────────────────────────────────────────────────

async def profile_view(update: Update, context, args):
    await catalog.load()
    q = update.callback_query
    uid = update.effective_user.id
    sub = args[0] if args else "show"

    if sub == "name":
        set_await(context, "profile_name")
        return await safe_edit(q.message, "✏️ اكتب اسمك كما تحب أن يظهر:",
                               kb([("❌ إلغاء", "PF:show")]))

    if sub == "w":
        return await safe_edit(q.message, "🕌 <b>اختر ولايتك:</b>", _wilaya_kb("PF:sw:", "PF:show"))

    if sub == "sw":
        i = int(args[1])
        if 0 <= i < len(WILAYAS):
            await users.set_profile(uid, wilaya=i)
        await q.answer("✅ تم الحفظ")
        sub = "show"

    if sub == "notif":
        return await _notif_view(q, uid)

    if sub == "t":
        enabled = await users.toggle_mute(uid, args[1])
        await q.answer("🔔 مفعّل" if enabled else "🔕 موقوف")
        return await _notif_view(q, uid)

    prof = await users.profile(uid)
    pts = await users.points_of(uid)
    rank = await users.rank_of(uid)
    year = catalog.node(prof.get("year"))
    spec = catalog.node(prof.get("spec"))
    w = prof.get("wilaya")
    wname = WILAYAS[int(w)][0] if w not in (None, "") and str(w).isdigit() and int(w) < len(WILAYAS) else "غير محددة"
    badges = users.badges_of(prof)
    streak = users.current_streak(prof)
    best = int(prof.get("streak_best") or 0)
    q_total, q_right = int(prof.get("q_total") or 0), int(prof.get("q_right") or 0)
    quiz_line = (f"📝 أجبت <b>{q_total}</b> سؤالاً — الدقة <b>{round(q_right * 100 / q_total)}%</b>\n"
                 if q_total else "")
    streak_line = f"🔥 السلسلة: <b>{streak}</b> يوماً (الأفضل {best})\n" if best else ""
    text = (
        "👤 <b>ملفي</b>\n\n"
        f"📛 الاسم: <b>{esc(users.display_name(prof, 'غير محدد'))}</b>\n"
        f"🎓 السنة: <b>{esc(year['name']) if year else 'غير محددة'}</b>\n"
        f"📚 التخصص: <b>{esc(spec['name']) if spec else 'غير محدد'}</b>\n"
        f"🕌 الولاية: <b>{esc(wname)}</b>\n\n"
        f"⭐ النقاط: <b>{pts}</b>" + (f"  ·  🏅 الترتيب: <b>{rank}</b>" if rank else "") + "\n"
        + quiz_line + streak_line
        + (f"🎖️ {' '.join(esc(b) for b in badges)}" if badges else "")
    )
    await safe_edit(q.message, text, kb(
        [("✏️ الاسم", "PF:name"), ("🎓 السنة والتخصص", "ON:start")],
        [("🕌 الولاية", "PF:w"), ("🔔 الإشعارات", "PF:notif")],
        [("🏠 الرئيسية", "home")],
    ))


async def _notif_view(q, uid):
    prof = await users.profile(uid)
    m = users.muted(prof)
    rows = [[(f"{'🔕' if k in m else '🔔'} {label}", f"PF:t:{k}")]
            for k, label in users.NOTIF_TYPES.items()]
    rows.append([("⬅️ رجوع", "PF:show"), ("🏠 الرئيسية", "home")])
    await safe_edit(q.message, "🔔 <b>الإشعارات</b>\nاضغط لتفعيل أو إيقاف أي إشعار:", kb(*rows))


@on_await("profile_name")
async def profile_name_input(update: Update, context, state):
    name = update.message.text.strip()[:40]
    await users.set_profile(update.effective_user.id, name=name)
    await update.message.reply_text(f"✅ تم حفظ الاسم: <b>{esc(name)}</b>",
                                    reply_markup=kb([("👤 ملفي", "PF:show"), ("🏠 الرئيسية", "home")]))


# ────────────────────────────────────────────────────────────────
#  الملاحظات
# ────────────────────────────────────────────────────────────────

async def notes_view(update: Update, context, args):
    q = update.callback_query
    uid = update.effective_user.id
    sub = args[0] if args else "0"

    if sub == "add":
        set_await(context, "note_add")
        return await safe_edit(q.message, "🗒️ اكتب ملاحظتك الآن:", kb([("❌ إلغاء", "NT:0")]))

    notes = await users.notes(uid)

    if sub == "v":
        i = int(args[1])
        if not (0 <= i < len(notes)):
            return await q.answer("غير موجودة")
        n = notes[i]
        return await safe_edit(q.message, f"🗒️ <b>ملاحظة #{i + 1}</b> · {esc(n.get('date', ''))}\n\n{esc(n['text'])}",
                               kb([("🗑️ حذف", f"NT:d:{i}"), ("⬅️ رجوع", "NT:0")]))

    if sub == "d":
        i = int(args[1])
        if 0 <= i < len(notes):
            notes.pop(i)
            await users.save_notes(uid, notes)
            await q.answer("🗑️ حُذفت")
        sub = "0"

    page = int(sub) if sub.isdigit() else 0
    rows = []
    start = page * 10
    for i, n in enumerate(notes[start:start + 10], start):
        label = n["text"][:35] + ("…" if len(n["text"]) > 35 else "")
        rows.append([(f"📄 {label}", f"NT:v:{i}")])
    rows.append(pager_row("NT:", page, len(notes), 10))
    rows.append([("➕ ملاحظة جديدة", "NT:add"), ("🏠 الرئيسية", "home")])
    text = f"🗒️ <b>ملاحظاتي</b> ({len(notes)})" if notes else "🗒️ <b>ملاحظاتي</b>\n\nلا ملاحظات بعد."
    await safe_edit(q.message, text, kb(*rows))


@on_await("note_add")
async def note_input(update: Update, context, state):
    uid = update.effective_user.id
    notes = await users.notes(uid)
    notes.append({"text": update.message.text.strip()[:3000],
                  "date": datetime.now(config.TZ).strftime("%Y-%m-%d %H:%M")})
    await users.save_notes(uid, notes)
    await update.message.reply_text("✅ حُفظت الملاحظة.",
                                    reply_markup=kb([("🗒️ ملاحظاتي", "NT:0"), ("🏠 الرئيسية", "home")]))


# ────────────────────────────────────────────────────────────────
#  التقويم
# ────────────────────────────────────────────────────────────────

def _days_text(n):
    return "اليوم ‼️" if n == 0 else ("غداً ❗" if n == 1 else f"بعد {n} يوماً")


async def calendar_view(update: Update, context, args):
    q = update.callback_query
    cal = await content.calendar()
    names = list(cal["sections"].keys())
    sub = args[0] if args else "home"

    if sub == "s":
        i = int(args[1])
        if not (0 <= i < len(names)):
            return await q.answer("غير موجود")
        return await safe_edit(q.message, f"🗓️ <b>{esc(names[i])}</b>\n\n{esc(cal['sections'][names[i]])}",
                               kb([("⬅️ رجوع", "C:home"), ("🏠 الرئيسية", "home")]))

    if sub == "ex":
        prof = await users.profile(update.effective_user.id)
        year = prof.get("year") if catalog.node(prof.get("year")) else None
        exams = await content.upcoming_exams(year)
        if not exams:
            text = "⏳ <b>الامتحانات القادمة</b>\n\nلا امتحانات مسجّلة حالياً."
        else:
            lines = ["⏳ <b>الامتحانات القادمة</b>\n"]
            for e in exams[:20]:
                lines.append(f"• <b>{esc(e['title'])}</b>\n   📅 {e['date']} — {_days_text(e['days'])}")
            text = "\n".join(lines)
        return await safe_edit(q.message, text, kb([("⬅️ رجوع", "C:home"), ("🏠 الرئيسية", "home")]))

    await catalog.load()
    rows = [[("⏳ الامتحانات القادمة", "C:ex")]]
    rows += [[(n, f"C:s:{i}")] for i, n in enumerate(names)]
    rows.append([("🏠 الرئيسية", "home")])
    await safe_edit(q.message, "🗓️ <b>التقويم الجامعي</b>\nاختر القسم:", kb(*rows))


# ────────────────────────────────────────────────────────────────
#  القاموس
# ────────────────────────────────────────────────────────────────

def _sorted_terms(t: dict):
    return sorted(t.keys(), key=normalize_ar)


async def terms_view(update: Update, context, args):
    q = update.callback_query
    t = await content.terms()
    names = _sorted_terms(t)
    sub = args[0] if args else "0"

    if sub == "ask":
        set_await(context, "term_search")
        return await safe_edit(q.message, "🔍 اكتب المصطلح الذي تبحث عنه:", kb([("❌ إلغاء", "T:0")]))

    if sub == "v":
        name = names[int(args[1])] if int(args[1]) < len(names) else None
        if not name:
            return await q.answer("غير موجود")
        return await safe_edit(q.message, f"📚 <b>{esc(name)}</b>\n\n{esc(t[name])}",
                               kb([("⬅️ رجوع", "T:0"), ("🏠 الرئيسية", "home")]))

    page = int(sub) if sub.isdigit() else 0
    if not names:
        return await safe_edit(q.message, "📚 <b>القاموس</b>\n\nلم يُضف أي مصطلح بعد.",
                               kb([("🏠 الرئيسية", "home")]))
    size = 16
    btns = [(n[:30], f"T:v:{i}") for i, n in enumerate(names)][page * size:(page + 1) * size]
    rows = pairs(btns, 2)
    rows.append(pager_row("T:", page, len(names), size))
    rows.append([("🔍 بحث", "T:ask"), ("🏠 الرئيسية", "home")])
    await safe_edit(q.message, f"📚 <b>القاموس الفقهي</b> ({len(names)} مصطلحاً)", kb(*rows))


@on_await("term_search")
async def term_search_input(update: Update, context, state):
    t = await content.terms()
    names = _sorted_terms(t)
    qn = normalize_ar(update.message.text)
    hits = [(i, n) for i, n in enumerate(names) if qn in normalize_ar(n)]
    if not hits:
        hits = [(i, n) for i, n in enumerate(names) if qn in normalize_ar(t[n])]
    if len(hits) == 1:
        i, n = hits[0]
        return await update.message.reply_text(f"📚 <b>{esc(n)}</b>\n\n{esc(t[n])}",
                                               reply_markup=kb([("📚 القاموس", "T:0"), ("🏠 الرئيسية", "home")]))
    rows = [[(n[:40], f"T:v:{i}")] for i, n in hits[:20]]
    rows.append([("📚 القاموس", "T:0"), ("🏠 الرئيسية", "home")])
    await update.message.reply_text(
        f"🔍 {len(hits)} نتيجة:" if hits else "لا نتائج. جرّب كلمة أخرى، أو اسأل 🤖 المساعد الذكي.",
        reply_markup=kb(*rows))


# ────────────────────────────────────────────────────────────────
#  الاستطلاع
# ────────────────────────────────────────────────────────────────

async def poll_vote(update: Update, context, args):
    q = update.callback_query
    p = await content.poll_doc.get()
    if not p.get("active") or str(p.get("id")) != args[0]:
        return await q.answer("🔒 هذا الاستطلاع مغلق.", show_alert=True)
    i = int(args[1])
    if not (0 <= i < len(p["options"])):
        return await q.answer("خيار غير صحيح")
    await content.poll_vote(update.effective_user.id, i)
    await q.answer(f"✅ سُجّل صوتك: {p['options'][i]}")
    counts, total = await content.poll_counts()
    lines = [f"🗳️ <b>{esc(p['question'])}</b>\n", f"المشاركون: {total}\n"]
    for j, opt in enumerate(p["options"]):
        pct = round(counts[j] * 100 / total) if total else 0
        mark = "✅ " if j == i else ""
        lines.append(f"{mark}{esc(opt)}: {counts[j]} ({pct}%)")
    try:
        await q.message.edit_text("\n".join(lines), reply_markup=q.message.reply_markup)
    except BadRequest:
        pass


# ────────────────────────────────────────────────────────────────
#  الأسئلة الشائعة
# ────────────────────────────────────────────────────────────────

async def faq_view(update: Update, context, args):
    q = update.callback_query
    items = await content.faq()
    sub = args[0] if args else "0"
    if sub == "v":
        i = int(args[1])
        if not 0 <= i < len(items):
            return await q.answer("غير موجود")
        back = "FAQ:0"
        rows = [[("⬅️ الأسئلة الشائعة", back), ("🏠 الرئيسية", "home")]]
        if context.user_data.get("free"):
            rows.insert(0, [("📨 لم يُجب سؤالي — أرسله للمشرفين", "FT:mf")])
        return await safe_edit(q.message, f"❓ <b>{esc(items[i]['q'])}</b>\n\n{esc(items[i]['a'])}", kb(*rows))
    page = int(sub) if sub.isdigit() else 0
    if not items:
        return await safe_edit(q.message, "❓ <b>الأسئلة الشائعة</b>\n\nلم تُضف أسئلة بعد.",
                               kb([("💬 راسل المشرفين", "MSG:ask"), ("🏠 الرئيسية", "home")]))
    size = 10
    rows = [[(it["q"][:60], f"FAQ:v:{i}")] for i, it in enumerate(items)][page * size:(page + 1) * size]
    rows.append(pager_row("FAQ:", page, len(items), size))
    rows.append([("💬 لم أجد جوابي — راسل المشرفين", "MSG:ask")])
    rows.append([("🏠 الرئيسية", "home")])
    await safe_edit(q.message, f"❓ <b>الأسئلة الشائعة</b> ({len(items)})", kb(*rows))


async def _suggest_faq(msg, context, text) -> bool:
    """إن وُجد سؤال شائع قريب يُعرض على الطالب قبل الإرسال. يعيد True إن عُرض."""
    hits = await content.faq_match(text)
    if not hits:
        return False
    items = await content.faq()
    rows = [[(f"💡 {items[i]['q'][:55]}", f"FAQ:v:{i}")] for i in hits]
    rows.append([("📨 لا، أرسل رسالتي للمشرفين", "FT:mf")])
    rows.append([("🏠 الرئيسية", "home")])
    await msg.reply_text("🔎 <b>قد تجد جوابك هنا مباشرة:</b>", reply_markup=kb(*rows))
    return True


# ────────────────────────────────────────────────────────────────
#  مراسلة المشرفين (تذاكر بحالة + ردود جاهزة)
# ────────────────────────────────────────────────────────────────

async def contact(update: Update, context, args):
    q = update.callback_query
    sub = args[0] if args else "ask"
    if sub == "sug":
        await catalog.load()
        nid = args[1] if len(args) > 1 else None
        set_await(context, "contact", kind="sug", nid=nid)
        where = f"\nالمادة: <b>{esc(catalog.path_text(nid))}</b>" if catalog.node(nid) else ""
        return await safe_edit(q.message, f"💬 <b>اقتراح درس</b>{where}\n\nاكتب ما تحتاجه (اسم الدرس، الأستاذ، أي تفاصيل):",
                               kb([("❌ إلغاء", "home")]))
    set_await(context, "contact", kind="msg")
    has_faq = bool(await content.faq())
    await safe_edit(q.message,
                    "💬 <b>راسل المشرفين</b>\n\nاكتب رسالتك الآن (نص، صورة، ملف أو تسجيل صوتي)، "
                    "وسيصلك الرد هنا بإذن الله.",
                    kb([("❓ تصفّح الأسئلة الشائعة أولاً", "FAQ:0")] if has_faq else None,
                       [("❌ إلغاء", "home")]))


@on_await("contact", any_type=True)
async def contact_input(update: Update, context, state):
    msg = update.effective_message
    kind = state.get("kind", "msg")
    if kind == "msg" and msg.text:
        context.user_data["free"] = {"text": msg.text[:500], "mid": msg.message_id, "kind": kind}
        if await _suggest_faq(msg, context, msg.text):
            return
        context.user_data.pop("free", None)
    await send_ticket(context, update.effective_user, msg.chat_id, msg.message_id, kind, state.get("nid"))


def ticket_kb(h: int, canned: list[str]):
    rows = [[(f"💬 {t[:28]}", f"CR:{h}:{i}")] for i, t in enumerate(canned[:6])]
    rows.append([("✅ عولجت (بدون رد)", f"CR:{h}:done")])
    return kb(*rows)


async def send_ticket(context, user, from_chat: int, mid: int, kind="msg", nid=None, preview=""):
    """ينسخ رسالة الطالب لمجموعة المشرفين مع رأس فيه أزرار الردود الجاهزة."""
    await catalog.load()
    prof = await users.profile(user.id)
    node = prof.get("spec") or prof.get("year")
    where = catalog.path_text(node) if catalog.node(node) else "—"
    title = {"msg": "📩 رسالة جديدة", "sug": "💡 اقتراح درس"}.get(kind, "📩 رسالة")
    uname = f" @{esc(user.username)}" if user.username else ""
    header = f"{title}\n\n👤 <b>{esc(user.full_name)}</b>{uname}\n🆔 <code>{user.id}</code>\n🎓 {esc(where)}"
    if nid and catalog.node(nid):
        header += f"\n📚 المادة: {esc(catalog.path_text(nid))}"
    header += "\n\n↩️ Reply على الرسالة للرد، أو اختر رداً جاهزاً"
    try:
        canned = await content.canned()
        h = await context.bot.send_message(config.ADMIN_CHAT_ID, header)
        await h.edit_reply_markup(ticket_kb(h.message_id, canned))
        c = await context.bot.copy_message(config.ADMIN_CHAT_ID, from_chat, mid,
                                           reply_to_message_id=h.message_id)
        await content.map_message(h.message_id, user.id, h.message_id)
        await content.map_message(c.message_id, user.id, h.message_id)
        await content.ticket_open(h.message_id, user.id, header, preview or title)
        await context.bot.send_message(user.id, "✅ وصلت رسالتك للمشرفين، وسيصلك الرد هنا بإذن الله 🌿",
                                       reply_markup=kb([("🏠 الرئيسية", "home")]))
    except Exception:
        log.exception("ticket failed")
        await context.bot.send_message(user.id, "⚠️ تعذّر إرسال رسالتك الآن، حاول بعد قليل.")


async def forward_to_admins(update: Update, context, kind="msg", nid=None):
    msg = update.effective_message
    await send_ticket(context, update.effective_user, msg.chat_id, msg.message_id, kind, nid,
                      preview=(msg.text or msg.caption or "📎 مرفق")[:80])


async def close_ticket_header(bot, h: int, by: str, how: str):
    """يغلق التذكرة ويحدّث رأسها في المجموعة."""
    t = await content.ticket_close(h)
    if not t:
        return False
    html = t.get("html", "").replace("\n\n↩️ Reply على الرسالة للرد، أو اختر رداً جاهزاً", "")
    try:
        await bot.edit_message_text(f"{html}\n\n✅ <b>{esc(how)}</b> — {esc(by)}",
                                    chat_id=config.ADMIN_CHAT_ID, message_id=h)
    except Exception:
        pass
    return True


# ────────────────────────────────────────────────────────────────
#  الرسائل الحرّة (بلا انتظار): نسأل الطالب ماذا يريد
# ────────────────────────────────────────────────────────────────

async def free_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if not msg.text:
        # صورة/ملف/صوت: تُرسل للمشرفين مباشرة
        return await forward_to_admins(update, context)
    text = msg.text.strip()
    context.user_data["free"] = {"text": text[:500], "mid": msg.message_id}
    short = text if len(text) <= 40 else text[:40] + "…"
    await msg.reply_text(
        f"ماذا تريد أن أفعل بـ «{esc(short)}»؟",
        reply_markup=kb(
            [("🔍 ابحث عنها في الدروس", "FT:s")],
            [("🤖 اسأل المساعد الذكي", "FT:ai")],
            [("💬 أرسلها للمشرفين", "FT:m")],
            [("🏠 الرئيسية", "home")],
        ))


async def free_choice(update: Update, context, args):
    q = update.callback_query
    choice = args[0]
    f = context.user_data.get("free")
    if not f:
        return await q.answer("انتهت صلاحية هذا الخيار — أعد كتابة رسالتك.", show_alert=True)
    if choice == "m":
        if await _suggest_faq(q.message, context, f["text"]):
            try:
                await q.message.delete()
            except Exception:
                pass
            return
        choice = "mf"
    context.user_data.pop("free", None)
    try:
        await q.message.delete()
    except Exception:
        pass
    if choice == "s":
        return await lessons_h.do_search(update, context, f["text"])
    if choice == "ai":
        from .ai import answer_question
        return await answer_question(update, context, f["text"])
    if choice == "mf":
        await send_ticket(context, update.effective_user, update.effective_user.id, f["mid"],
                          f.get("kind", "msg"), preview=f["text"])


# ────────────────────────────────────────────────────────────────
#  ردود المشرفين في المجموعة
# ────────────────────────────────────────────────────────────────

async def admin_group_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if not msg or not msg.reply_to_message:
        return
    m = await content.lookup_message(msg.reply_to_message.message_id)
    if not m:
        return
    sid = m["s"]
    try:
        await context.bot.send_message(sid, "📩 <b>رد من المشرفين:</b>")
        await context.bot.copy_message(sid, msg.chat_id, msg.message_id)
        await content.map_message(msg.message_id, sid, m.get("h"))
        if m.get("h"):
            await close_ticket_header(context.bot, m["h"], update.effective_user.full_name or "", "رُدّ عليها")
        try:
            await msg.set_reaction("👍")
        except Exception:
            await msg.reply_text("✅ أُرسل الرد للطالب.")
    except Forbidden:
        await msg.reply_text("⚠️ الطالب أوقف البوت، لم يصله الرد.")
        await users.remove_users([sid])
    except Exception as e:
        log.exception("admin reply failed")
        await msg.reply_text(f"⚠️ تعذّر إرسال الرد: {esc(str(e)[:200])}")


async def canned_reply(update: Update, context, args):
    """CR:<header_id>:<رقم الرد|done> — يُضغط في مجموعة المشرفين."""
    from ..common import is_admin
    q = update.callback_query
    if not await is_admin(update.effective_user.id, context.bot):
        return await q.answer("للمشرفين فقط", show_alert=True)
    h = int(args[0])
    t = await content.ticket_get(h)
    m = await content.lookup_message(h)
    sid = (t or {}).get("s") or (m or {}).get("s")
    who = update.effective_user.full_name or ""
    if args[1] == "done":
        await close_ticket_header(context.bot, h, who, "عولجت")
        return await q.answer("✅ أُغلقت")
    canned = await content.canned()
    i = int(args[1])
    if not sid or not 0 <= i < len(canned):
        return await q.answer("غير متاح", show_alert=True)
    try:
        await context.bot.send_message(sid, f"📩 <b>رد من المشرفين:</b>\n\n{esc(canned[i])}")
    except Forbidden:
        await users.remove_users([sid])
        return await q.answer("الطالب أوقف البوت", show_alert=True)
    await close_ticket_header(context.bot, h, who, f"رُدّ عليها: «{canned[i][:30]}»")
    await q.answer("✅ أُرسل الرد")


# ────────────────────────────────────────────────────────────────
#  جدول المحاضرات
# ────────────────────────────────────────────────────────────────

def lecture_line(e, now_hm=None) -> str:
    t = e["start"] + (f"–{e['end']}" if e.get("end") else "")
    extra = " · ".join(x for x in (e.get("room"), e.get("prof")) if x)
    mark = ""
    if now_hm:
        if e.get("end") and e["start"] <= now_hm < e["end"]:
            mark = " 🟢 الآن"
        elif (e.get("end") or e["start"]) <= now_hm:
            mark = " ✔️"
    return f"🕘 <code>{t}</code> <b>{esc(e['subj'])}</b>{mark}" + (f"\n      <i>{esc(extra)}</i>" if extra else "")


async def timetable_view(update: Update, context, args):
    q = update.callback_query
    await catalog.load()
    prof = await users.profile(update.effective_user.id)
    nid, tt = await content.timetable_for([prof.get("spec"), prof.get("year")])
    sub = args[0] if args else "t"
    if not prof.get("year"):
        return await safe_edit(q.message, "📅 حدّد سنتك وتخصصك أولاً لأعرض جدولك.",
                               kb([("🎓 حدّد سنتك", "ON:start")], [("🏠 الرئيسية", "home")]))
    if not tt:
        return await safe_edit(q.message, "📅 لم يُضف جدول المحاضرات لتخصصك بعد.\n"
                               "<i>يمكنك تنبيه المشرفين من «💬 راسل المشرفين».</i>",
                               kb([("🏠 الرئيسية", "home")]))
    days = content.DAYS
    ti = content.today_index()
    head = f"📅 <b>جدول المحاضرات</b>\n<i>{esc(catalog.path_text(nid))}</i>\n"
    if sub == "w":
        lines = [head]
        for d in range(7):
            ent = [e for e in tt if e["day"] == d]
            if ent:
                lines.append(f"\n<b>{'👉 ' if d == ti else ''}{days[d]}</b>")
                lines += [lecture_line(e) for e in ent]
        text = "\n".join(lines)
        nav = [("📍 اليوم", "TT:t")]
    else:
        d = int(args[1]) if len(args) > 1 and args[1].isdigit() else ti
        ent = [e for e in tt if e["day"] == d]
        now_hm = datetime.now(config.TZ).strftime("%H:%M") if d == ti else None
        label = "اليوم" if d == ti else ("غداً" if d == (ti + 1) % 7 else "")
        lines = [head, f"<b>{days[d]}</b>" + (f" ({label})" if label else "")]
        lines += [lecture_line(e, now_hm) for e in ent] or ["لا محاضرات 🌿"]
        text = "\n".join(lines)
        nav = [("◀️", f"TT:d:{(d - 1) % 7}"), ("📍 اليوم", "TT:t"), ("▶️", f"TT:d:{(d + 1) % 7}")]
    await safe_edit(q.message, text, kb(nav, [("🗓️ الأسبوع كاملاً", "TT:w")], [("🏠 الرئيسية", "home")]))


ROUTES = {
    "home": home, "TT": timetable_view, "H": help_view, "noop": noop, "ON": onboard, "PF": profile_view,
    "NT": notes_view, "C": calendar_view, "T": terms_view, "POLL": poll_vote,
    "MSG": contact, "FT": free_choice, "FAQ": faq_view, "CR": canned_reply,
}

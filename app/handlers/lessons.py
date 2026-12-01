# ================================================================
#  handlers/lessons.py — تصفّح الدروس، فتحها، البحث، المفضلة، الجديد
# ================================================================

from telegram import Update, InlineKeyboardButton as Btn, InlineKeyboardMarkup as Kb
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from .. import catalog, users, config, content
from ..catalog import CAT_ICON, CATS
from ..common import set_await, on_await
from ..ui import esc, kb, pager_row, safe_edit

PAGE = config.PAGE_SIZE


def lesson_label(les, show_path=False) -> str:
    icon = CAT_ICON.get(les.get("cat"), "📄")
    new = " 🆕" if catalog.is_new(les) else ""
    label = f"{icon} {les['title']}{new}"
    if show_path:
        subj = catalog.node(les["subj"])
        if subj:
            label += f" · {subj['name']}"
    return label[:120]


# ────────────────────────────────────────────────────────────────
#  التصفّح
# ────────────────────────────────────────────────────────────────

async def browse(update: Update, context: ContextTypes.DEFAULT_TYPE, args):
    await catalog.load()
    q = update.callback_query
    nid = args[0] if args else "root"
    cat = args[1] if len(args) > 1 else "a"
    page = int(args[2]) if len(args) > 2 and args[2].isdigit() else 0

    if nid != "root" and not catalog.node(nid):
        return await safe_edit(q.message, "⚠️ هذا القسم لم يعد موجوداً.", kb([("📚 الدروس", "N:root")], [("🏠 الرئيسية", "home")]))

    node = catalog.node(nid) if nid != "root" else None
    parent_cb = "home" if node is None else (f"N:{node['parent']}" if node.get("parent") else "N:root")

    # المادة: قائمة الدروس
    if node and node["kind"] == "subj":
        items = catalog.lessons_of(nid)
        cats_present = sorted({l.get("cat", "dars") for l in items}, key=list(CATS).index)
        shown = items if cat == "a" else [l for l in items if l.get("cat") == cat]
        start = page * PAGE
        rows = [[(lesson_label(l), f"L:{l['id']}")] for l in shown[start:start + PAGE]]
        if len(cats_present) > 1:
            frow = [(("✅ " if cat == "a" else "") + "الكل", f"N:{nid}:a")]
            for c in cats_present:
                lbl = CATS[c].split()[-1]
                frow.append(((("✅ " if cat == c else "") + lbl), f"N:{nid}:{c}"))
            rows.append(frow)
        rows.append(pager_row(f"N:{nid}:{cat}:", page, len(shown), PAGE))
        nq = (await content.quiz_count_by_subj()).get(nid, 0)
        if nq:
            rows.append([(f"📝 اختبر نفسك في هذه المادة ({nq} ❓)", f"Q:go:s{nid}")])
        rows.append([("💬 اقترح درساً لهذه المادة", f"MSG:sug:{nid}")])
        rows.append([("⬅️ رجوع", parent_cb), ("🏠 الرئيسية", "home")])
        header = f"📖 <b>{esc(node['name'])}</b>\n<i>{esc(catalog.path_text(node['parent']))}</i>\n\n"
        if not items:
            header += "📭 لا توجد دروس بعد في هذه المادة."
        elif not shown:
            header += "لا توجد عناصر من هذا التصنيف."
        else:
            header += f"اختر الدرس ({len(shown)}):"
        return await safe_edit(q.message, header, kb(*rows))

    # مستوى أعلى: قائمة الأبناء
    kids = catalog.children(nid)
    rows = []
    for k in kids:
        cnt = catalog.count_lessons(k["id"])
        label = f"{k['name']}  · {cnt} 📄" if cnt else k["name"]
        rows.append([(label, f"N:{k['id']}")])
    rows.append([("⬅️ رجوع", parent_cb), ("🏠 الرئيسية", "home")])
    if node is None:
        title = "📘 <b>اختر السنة الدراسية:</b>"
        if not kids:
            title = "📭 لا توجد دروس بعد."
    else:
        next_kind = catalog.KINDS[min(catalog.KINDS.index(node["kind"]) + 1, 3)]
        title = f"<b>{esc(catalog.path_text(nid))}</b>\nاختر {catalog.KIND_LABEL[next_kind]}:"
        if not kids:
            title += "\n\n📭 فارغ حالياً."
    return await safe_edit(q.message, title, kb(*rows))


# ────────────────────────────────────────────────────────────────
#  فتح الدرس + الإعجاب + المفضلة
# ────────────────────────────────────────────────────────────────

def social_kb(les, s) -> Kb:
    lid = les["id"]
    ai_row = [("🤖 المساعد في هذا الدرس: ملخص · أسئلة · صوت", f"X:m:{lid}")] if les.get("file") else None
    return kb(
        [(f"{'❤️' if s['liked'] else '🤍'} أفادني ({s['likes']})", f"LK:{lid}"),
         (f"{'⭐ في المفضلة' if s['fav'] else '☆ أضف للمفضلة'}", f"FV:{lid}")],
        ai_row,
        [("📂 دروس المادة", f"N:{les['subj']}"), ("🏠 الرئيسية", "home")],
    )


async def open_lesson(update: Update, context, args):
    await catalog.load()
    q = update.callback_query
    uid = update.effective_user.id
    les = catalog.lesson(args[0]) if args else None
    if not les:
        return await q.answer("⚠️ هذا الدرس لم يعد موجوداً.", show_alert=True)
    s = await users.lesson_social(uid, les["id"])
    caption = (f"{CAT_ICON.get(les.get('cat'), '📄')} <b>{esc(les['title'])}</b>\n"
               f"<i>{esc(catalog.path_text(les['subj']))}</i>")
    markup = social_kb(les, s)
    chat_id = update.effective_chat.id
    if les.get("url"):
        markup = Kb([[Btn("🔗 فتح الرابط", url=les["url"])]] + list(markup.inline_keyboard))
        await context.bot.send_message(chat_id, caption, reply_markup=markup,
                                       disable_web_page_preview=False)
    else:
        try:
            await context.bot.send_document(chat_id, les["file"], caption=caption,
                                            reply_markup=markup)
        except BadRequest as e:
            await context.bot.send_message(
                chat_id, "⚠️ تعذّر إرسال هذا الملف (قد يكون معرّفه منتهياً). "
                         "تم إبلاغ المشرفين.")
            await _report_broken(context, les, str(e))
            return
    await users.count_download(les["id"])
    await users.push_recent(uid, les["id"])


async def _report_broken(context, les, err):
    try:
        await context.bot.send_message(
            config.ADMIN_CHAT_ID,
            f"⚠️ ملف معطوب: <b>{esc(les['title'])}</b>\n{esc(catalog.path_text(les['subj']))}\n"
            f"<code>{esc(err[:200])}</code>")
    except Exception:
        pass


async def like(update: Update, context, args):
    await catalog.load()
    q = update.callback_query
    les = catalog.lesson(args[0])
    if not les:
        return await q.answer("⚠️ الدرس غير موجود.")
    added, _ = await users.toggle_like(update.effective_user.id, les["id"])
    await q.answer("❤️ شكراً لتقييمك!" if added else "أُزيل التقييم")
    s = await users.lesson_social(update.effective_user.id, les["id"])
    try:
        await q.message.edit_reply_markup(_merge_url(q, social_kb(les, s), les))
    except BadRequest:
        pass


async def fav(update: Update, context, args):
    await catalog.load()
    q = update.callback_query
    les = catalog.lesson(args[0])
    if not les:
        return await q.answer("⚠️ الدرس غير موجود.")
    added = await users.toggle_fav(update.effective_user.id, les["id"])
    await q.answer("⭐ أُضيف إلى المفضلة" if added else "أُزيل من المفضلة")
    s = await users.lesson_social(update.effective_user.id, les["id"])
    try:
        await q.message.edit_reply_markup(_merge_url(q, social_kb(les, s), les))
    except BadRequest:
        pass


def _merge_url(q, markup, les):
    if les.get("url"):
        return Kb([[Btn("🔗 فتح الرابط", url=les["url"])]] + list(markup.inline_keyboard))
    return markup


# ────────────────────────────────────────────────────────────────
#  قوائم: المفضلة، آخر ما فتح، الجديد، نتائج البحث
# ────────────────────────────────────────────────────────────────

def _list_view(title, lessons, prefix, page, empty_text, extra_rows=(), suffix=""):
    start = page * PAGE
    rows = [[(lesson_label(l, show_path=True), f"L:{l['id']}")] for l in lessons[start:start + PAGE]]
    rows.append(pager_row(prefix, page, len(lessons), PAGE, suffix))
    rows += list(extra_rows)
    rows.append([("🏠 الرئيسية", "home")])
    text = f"{title}\n\n" + (f"({len(lessons)})" if lessons else empty_text)
    return text, kb(*rows)


async def fav_list(update, context, args):
    await catalog.load()
    page = int(args[0]) if args and args[0].isdigit() else 0
    ids = await users.favs(update.effective_user.id)
    lessons = [catalog.lesson(i) for i in ids if catalog.lesson(i)]
    lessons.sort(key=lambda l: l["title"])
    t, k = _list_view("⭐ <b>المفضلة</b>", lessons, "FAV:", page,
                      "لا شيء بعد. اضغط ☆ تحت أي درس لإضافته هنا.")
    await safe_edit(update.callback_query.message, t, k)


async def recent_list(update, context, args):
    await catalog.load()
    ids = await users.recent(update.effective_user.id)
    lessons = [catalog.lesson(i) for i in ids if catalog.lesson(i)]
    t, k = _list_view("🕘 <b>آخر ما فتحت</b>", lessons, "REC:", 0, "لم تفتح أي درس بعد.")
    await safe_edit(update.callback_query.message, t, k)


async def new_list(update, context, args):
    await catalog.load()
    page = int(args[0]) if args and args[0].isdigit() else 0
    prof = await users.profile(update.effective_user.id)
    mine = args[1] == "me" if len(args) > 1 else bool(prof.get("year"))
    under = (prof.get("spec") or prof.get("year")) if mine else None
    if under and not catalog.node(under):
        under = None
    lessons = [l for l in catalog.recent_lessons(100, under=under) if catalog.is_new(l)]
    extra = []
    if prof.get("year"):
        extra.append([("🌐 جديد كل السنوات" if under else "🎓 جديد سنتي فقط",
                       f"NEW:0:{'all' if under else 'me'}")])
    t, k = _list_view(f"🆕 <b>الدروس الجديدة</b> (آخر {config.NEW_DAYS} يوماً)"
                      + ("\n🎓 سنتك فقط" if under else ""),
                      lessons, "NEW:", page, "لا دروس جديدة حالياً.", extra,
                      suffix=f":{'me' if under else 'all'}")
    await safe_edit(update.callback_query.message, t, k)


# ────────────────────────────────────────────────────────────────
#  البحث
# ────────────────────────────────────────────────────────────────

async def search_ask(update, context, args):
    set_await(context, "search")
    await safe_edit(update.callback_query.message,
                    "🔍 <b>البحث في الدروس</b>\n\nاكتب كلمة أو أكثر من عنوان الدرس أو اسم المادة:\n"
                    "<i>مثال: زكاة، أصول الفقه 2، امتحان عقيدة</i>",
                    kb([("❌ إلغاء", "home")]))


@on_await("search")
async def search_input(update: Update, context, state):
    await do_search(update, context, update.message.text)


async def do_search(update: Update, context, query: str):
    await catalog.load()
    query = (query or "").strip()[:80]
    results = catalog.search(query)
    subjects = catalog.search_nodes(query, 5)
    rows = [[(f"📁 {s['name']} · {catalog.count_lessons(s['id'])} 📄", f"N:{s['id']}")] for s in subjects]
    rows += [[(lesson_label(l, show_path=True), f"L:{l['id']}")] for l in results[:20]]
    rows += [[("🔍 بحث جديد", "S:ask"), ("🏠 الرئيسية", "home")]]
    if results or subjects:
        text = f"🔍 نتائج «<b>{esc(query)}</b>»: {len(results)} درس"
        if len(results) > 20:
            text += " (أول 20 — دقّق كلمات البحث)"
    else:
        text = f"🔍 لا نتائج لـ «<b>{esc(query)}</b>».\nجرّب كلمة أقصر أو اسم المادة."
    await update.effective_message.reply_text(text, reply_markup=kb(*rows))


async def cmd_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.args:
        return await do_search(update, context, " ".join(context.args))
    set_await(context, "search")
    await update.message.reply_text("🔍 اكتب ما تبحث عنه:", reply_markup=kb([("❌ إلغاء", "home")]))


ROUTES = {
    "N": browse, "L": open_lesson, "LK": like, "FV": fav,
    "FAV": fav_list, "REC": recent_list, "NEW": new_list, "S": search_ask,
}

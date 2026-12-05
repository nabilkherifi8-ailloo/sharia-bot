# ================================================================
#  handlers/library.py — 🏛️ المكتبة المصغّرة
#  ─────────────────────────────────────────────────────────────
#  للطالب (LB:…):  الأقسام · الكتب · بطاقة الكتاب · تحميل · بحث
#                  · أحدث الكتب · مقترح لسنتك · اسأل عن الكتاب
#  للمشرف (A:lb…): الأقسام وترتيبها · رفع كتب دفعة واحدة · تعديل
#                  العنوان والمؤلف والمستوى · اقتراح لسنوات · نقل · حذف
# ================================================================

import os
import logging

from telegram import Update
from telegram.error import BadRequest

from .. import library, catalog, users, config, content, ai_core
from ..common import set_await, clear_await, on_await
from ..ui import esc, kb, pairs, pager_row, safe_edit

log = logging.getLogger(__name__)

PAGE = 8


def _can_ask(b) -> bool:
    """المساعد يقرأ الكتاب إن كان PDF صغيراً (حد تنزيل البوت 20MB)."""
    name = (b.get("fname") or "").lower()
    is_pdf = name.endswith(".pdf") or not name
    return is_pdf and 0 < (b.get("size") or 0) <= ai_core.MAX_PDF_BYTES


def _book_rows(books, back_rows=()):
    return [[(library.label(b)[:60], f"LB:b:{b['id']}")] for b in books] + list(back_rows)


# ════════════════════════════════════════════════════════════════
#  الطالب
# ════════════════════════════════════════════════════════════════

async def home(update: Update, context, args=None):
    await library.load()
    prof = await users.profile(update.effective_user.id)
    total = library.count()
    cat_btns = [(f"{c['name']} ({library.count(c['id'])})", f"LB:c:{c['id']}") for c in library.cats()]
    rows = pairs(cat_btns, 2)
    rows.append([("🔍 بحث في المكتبة", "LB:s"), ("🆕 أحدث الكتب", "LB:new")])
    year = prof.get("year")
    if catalog.node(year) and library.for_year(year):
        rows.append([(f"📌 مقترح لـ{catalog.node(year)['name']}", "LB:rec")])
    rows.append([("🏠 الرئيسية", "home")])
    text = ("🏛️ <b>المكتبة</b>\n\n"
            f"كتب مختارة لطالب الشريعة، مرتّبة حسب العلم — {library.n_books(total, True)}.\n"
            "اختر قسماً، أو ابحث بعنوان الكتاب أو اسم مؤلفه.")
    if not total:
        text += "\n\n<i>المكتبة قيد التجهيز، يضيف المشرفون الكتب قريباً بإذن الله.</i>"
    await _show(update, text, kb(*rows))


async def _show(update, text, markup):
    q = update.callback_query
    if q:
        await safe_edit(q.message, text, markup)
    else:
        await update.effective_message.reply_text(text, reply_markup=markup)


LEVEL_HINT = {"1": "يبدأ به الطالب: متون ومختصرات وشروح ميسّرة",
              "2": "بعد إتقان المبادئ: شروح أوسع وكتب الدراسة",
              "3": "للتعمّق والبحث: المطوّلات والمراجع"}


async def cat_view(update: Update, context, args):
    """القسم ← اختيار المستوى (مبتدئ، متوسط، متقدم)."""
    await library.load()
    cid = args[0]
    c = library.cat(cid)
    if not c:
        return await home(update, context)
    total = library.count(cid)
    rows = [[(f"{library.LEVELS[lv]} ({len(library.books_at(cid, lv))})", f"LB:l:{cid}:{lv}:0")]
            for lv in ("1", "2", "3")]
    other = len(library.books_at(cid, "n"))
    if other:
        rows.append([(f"📚 دون تصنيف ({other})", f"LB:l:{cid}:n:0")])
    if total:
        rows.append([("📋 كل كتب القسم", f"LB:l:{cid}:a:0")])
    rows.append([("🏛️ المكتبة", "LB:h"), ("🏠 الرئيسية", "home")])
    text = (f"<b>{esc(c['name'])}</b> — {library.n_books(total)}\n\nاختر المستوى:\n"
            + "\n".join(f"{library.LEVELS[lv]}: <i>{LEVEL_HINT[lv]}</i>" for lv in ("1", "2", "3")))
    await _show(update, text, kb(*rows))


async def level_view(update: Update, context, args):
    """كتب القسم في مستوى معيّن."""
    await library.load()
    cid, lv = args[0], args[1] if len(args) > 1 else "a"
    page = int(args[2]) if len(args) > 2 else 0
    c = library.cat(cid)
    if not c:
        return await home(update, context)
    if lv not in ("1", "2", "3", "n", "a"):
        lv = "a"
    books = library.books_at(cid, lv)
    start = page * PAGE
    rows = _book_rows(books[start:start + PAGE])
    pr = pager_row(f"LB:l:{cid}:{lv}:", page, len(books), PAGE)
    if pr:
        rows.append(pr)
    rows.append([("⬅️ المستويات", f"LB:c:{cid}"), ("🏛️ المكتبة", "LB:h")])
    name = {"n": "📚 دون تصنيف", "a": "📋 كل الكتب"}.get(lv) or library.LEVELS[lv]
    text = f"<b>{esc(c['name'])}</b> ← {name} — {library.n_books(len(books))}"
    if not books:
        text += "\n\n<i>لا كتب في هذا المستوى بعد.</i>"
    await _show(update, text, kb(*rows))


async def book_view(update: Update, context, args):
    await library.load()
    b = library.book(args[0]) if args else None
    if not b:
        return await update.callback_query.answer("⚠️ هذا الكتاب لم يعد موجوداً.", show_alert=True)
    c = library.cat(b["cat"]) or {"name": "—"}
    dl = await library.downloads(b["id"])
    lines = [f"📕 <b>{esc(b['title'])}</b>"]
    if b.get("author"):
        lines.append(f"✍️ {esc(b['author'])}")
    lines.append(f"🗂️ {esc(c['name'])}")
    if b.get("level"):
        lines.append(f"🎚️ المستوى: {library.LEVELS[b['level']]}")
    lines.append(f"💾 {library.human_size(b.get('size'))}  ·  📥 {library.n_downloads(dl)}")
    rows = [[("📥 تحميل الكتاب", f"LB:d:{b['id']}")]]
    if _can_ask(b):
        rows.append([("🤖 اسأل عن هذا الكتاب", f"LB:q:{b['id']}")])
    lv = b.get("level") or "n"
    back = library.LEVELS[lv].split()[-1] if lv != "n" else "القسم"
    rows.append([(f"⬅️ {back}", f"LB:l:{b['cat']}:{lv}:0"), ("🏛️ المكتبة", "LB:h")])
    await _show(update, "\n".join(lines), kb(*rows))


async def download(update: Update, context, args):
    await library.load()
    b = library.book(args[0]) if args else None
    q = update.callback_query
    if not b:
        return await q.answer("⚠️ هذا الكتاب لم يعد موجوداً.", show_alert=True)
    caption = f"📕 <b>{esc(b['title'])}</b>" + (f"\n✍️ {esc(b['author'])}" if b.get("author") else "")
    rows = []
    if _can_ask(b):
        rows.append([("🤖 اسأل عن هذا الكتاب", f"LB:q:{b['id']}")])
    rows.append([("🏛️ المكتبة", "LB:h"), ("🏠 الرئيسية", "home")])
    chat_id = update.effective_chat.id
    try:
        await context.bot.send_document(chat_id, b["file"], caption=caption, reply_markup=kb(*rows))
    except BadRequest as e:
        await context.bot.send_message(chat_id, "⚠️ تعذّر إرسال هذا الكتاب حالياً. تم إبلاغ المشرفين.")
        try:
            await context.bot.send_message(config.ADMIN_CHAT_ID,
                                           f"⚠️ كتاب معطوب في المكتبة: <b>{esc(b['title'])}</b>\n"
                                           f"<code>{esc(str(e)[:200])}</code>")
        except Exception:
            pass
        return
    await library.count_download(b["id"])


async def ask(update: Update, context, args):
    await library.load()
    b = library.book(args[0]) if args else None
    q = update.callback_query
    if not b or not _can_ask(b):
        return await q.answer("المساعد متاح لكتب PDF التي لا تتجاوز 18MB.", show_alert=True)
    if not ai_core.enabled():
        return await q.answer("⚠️ المساعد الذكي غير مفعّل حالياً.", show_alert=True)
    bid = b["id"]
    if (context.user_data.get("xl") or {}).get("lid") != bid:
        context.user_data["xl"] = {"lid": bid, "hist": []}
    set_await(context, "ai_lesson", lid=bid)
    await context.bot.send_message(
        update.effective_chat.id,
        f"🤖 <b>اسأل عن الكتاب</b>\n📕 <b>{esc(b['title'])}</b>\n\n"
        "✍️ اكتب سؤالك الآن، وسأجيبك من الكتاب نفسه مع رقم الصفحة.\n"
        "<i>يمكنك المتابعة بأسئلة متتالية.</i>",
        reply_markup=kb([("📕 بطاقة الكتاب", f"LB:b:{bid}"), ("🏠 الرئيسية", "home")]))


async def search_ask(update: Update, context, args=None):
    set_await(context, "lib_search")
    await _show(update, "🔍 <b>بحث في المكتبة</b>\n\n✍️ اكتب عنوان الكتاب أو اسم المؤلف (أو جزءاً منه):",
                kb([("❌ إلغاء", "LB:h")]))


@on_await("lib_search")
async def search_input(update: Update, context, state):
    await library.load()
    query = update.message.text.strip()[:80]
    res = library.search(query)
    rows = _book_rows(res[:15], [[("🔍 بحث آخر", "LB:s"), ("🏛️ المكتبة", "LB:h")]])
    text = (f"🔍 نتائج «{esc(query)}» في المكتبة: {library.n_books(len(res), True)}" if res else
            f"🔍 لا كتاب يطابق «{esc(query)}».\n<i>جرّب كلمة أقصر، أو تصفّح الأقسام.</i>")
    await update.message.reply_text(text, reply_markup=kb(*rows))


async def newest(update: Update, context, args=None):
    await library.load()
    books = library.recent(15)
    text = "🆕 <b>أحدث ما أضيف إلى المكتبة</b>" if books else "🆕 لم تُضف كتب بعد."
    await _show(update, text, kb(*_book_rows(books, [[("🏛️ المكتبة", "LB:h"), ("🏠 الرئيسية", "home")]])))


async def recommended(update: Update, context, args=None):
    await library.load()
    year = (await users.profile(update.effective_user.id)).get("year")
    books = library.for_year(year) if catalog.node(year) else []
    name = catalog.node(year)["name"] if catalog.node(year) else "سنتك"
    text = (f"📌 <b>كتب يقترحها المشرفون لطلاب {esc(name)}</b>" if books else
            "📌 لا كتب مقترحة لسنتك بعد. (حدّد سنتك من ⚙️ ملفي إن لم تفعل)")
    await _show(update, text, kb(*_book_rows(books, [[("🏛️ المكتبة", "LB:h"), ("🏠 الرئيسية", "home")]])))


async def route(update: Update, context, args):
    sub = args[0] if args else "h"
    fn = {"h": home, "c": cat_view, "l": level_view, "b": book_view, "d": download, "q": ask,
          "s": search_ask, "new": newest, "rec": recommended}.get(sub)
    if not fn:
        return await update.callback_query.answer("؟")
    return await fn(update, context, args[1:])


ROUTES = {"LB": route}


# ════════════════════════════════════════════════════════════════
#  المشرف (تحت A: فتمرّ بفحص الصلاحيات في admin.route)
# ════════════════════════════════════════════════════════════════

async def _audit(update, action):
    await content.audit(update.effective_user.id, update.effective_user.full_name or "", action)


async def a_lib(update, context, args):
    await library.load()
    clear_await(context)
    context.user_data.pop("lupl", None)
    rows = [[(f"{c['name']} ({library.count(c['id'])})", f"A:lbc:{c['id']}:0")] for c in library.cats()]
    rows.append([("➕ قسم جديد", "A:lba"), ("🛠️ اللوحة", "A:home")])
    dl = await library.total_downloads()
    await safe_edit(update.callback_query.message,
                    f"🏛️ <b>إدارة المكتبة</b> — {library.n_books(library.count())} · {library.n_downloads(dl)}\n\n"
                    "اختر قسماً لرفع الكتب إليه أو تعديلها.", kb(*rows))


async def a_cat(update, context, args):
    await library.load()
    cid, page = args[0], int(args[1]) if len(args) > 1 else 0
    c = library.cat(cid)
    if not c:
        return await a_lib(update, context, [])
    books = library.books_of(cid)
    start = page * PAGE
    rows = [[("📥 رفع كتب هنا", f"A:lbu:{cid}")]]
    rows += [[((library.LEVEL_ICON[b.get("level") or ""] + library.label(b)[1:])[:60], f"A:lbb:{b['id']}")]
             for b in books[start:start + PAGE]]
    pr = pager_row(f"A:lbc:{cid}:", page, len(books), PAGE)
    if pr:
        rows.append(pr)
    rows.append([("✏️ تسمية", f"A:lbr:{cid}"), ("⬆️", f"A:lbup:{cid}"), ("⬇️", f"A:lbdn:{cid}"),
                 ("🗑️", f"A:lbx:{cid}")])
    rows.append([("⬅️ المكتبة", "A:lb")])
    await safe_edit(update.callback_query.message,
                    f"<b>{esc(c['name'])}</b> — {library.n_books(len(books))}\n"
                    + " · ".join(f"{library.LEVELS[lv]} {len(library.books_at(cid, lv))}" for lv in ("1", "2", "3"))
                    + (f" · 📕 دون تصنيف {len(library.books_at(cid, 'n'))}" if library.books_at(cid, "n") else "")
                    + "\n\nاضغط كتاباً لتعديله (الرمز قبل العنوان = مستواه).", kb(*rows))


async def a_cat_add(update, context, args):
    set_await(context, "a_lib_cat")
    await safe_edit(update.callback_query.message,
                    "➕ أرسل اسم القسم الجديد (يمكنك أن تبدأه برمز، مثل: <code>🌿 الرقائق والآداب</code>):",
                    kb([("❌ إلغاء", "A:lb")]))


@on_await("a_lib_cat", admin=True)
async def a_cat_add_input(update: Update, context, state):
    await library.load()
    name = update.message.text.strip()
    cid = state.get("cid")
    if cid and library.cat(cid):
        await library.rename_cat(cid, name)
        await _audit(update, f"أعاد تسمية قسم في المكتبة: {name}")
    else:
        cid = await library.add_cat(name)
        await _audit(update, f"أضاف قسماً للمكتبة: {name}")
    await update.message.reply_text(f"✅ القسم: <b>{esc(library.cat(cid)['name'])}</b>",
                                    reply_markup=kb([("📂 فتح القسم", f"A:lbc:{cid}:0"), ("🏛️ المكتبة", "A:lb")]))


async def a_cat_rename(update, context, args):
    set_await(context, "a_lib_cat", cid=args[0])
    await safe_edit(update.callback_query.message, "✏️ أرسل الاسم الجديد للقسم:",
                    kb([("❌ إلغاء", f"A:lbc:{args[0]}:0")]))


async def a_cat_move(update, context, args, delta):
    await library.load()
    await library.move_cat(args[0], delta)
    await a_lib(update, context, [])


async def a_cat_delete(update, context, args):
    await library.load()
    c = library.cat(args[0])
    if not c:
        return await a_lib(update, context, [])
    if c.get("items"):
        return await update.callback_query.answer("لا يُحذف القسم إلا إذا كان فارغاً — انقل كتبه أو احذفها أولاً.",
                                                  show_alert=True)
    await safe_edit(update.callback_query.message, f"🗑️ حذف القسم «{esc(c['name'])}»؟",
                    kb([("✅ احذف", f"A:lbxok:{c['id']}"), ("❌ تراجع", f"A:lbc:{c['id']}:0")]))


async def a_cat_delete_ok(update, context, args):
    await library.load()
    if not await library.delete_cat(args[0]):
        return await update.callback_query.answer("لا يُحذف القسم إلا إذا كان فارغاً — انقل كتبه أو احذفها أولاً.",
                                                  show_alert=True)
    await _audit(update, "حذف قسماً فارغاً من المكتبة")
    await a_lib(update, context, [])


# ── بطاقة الكتاب للمشرف ──

async def a_book(update, context, args):
    await library.load()
    b = library.book(args[0])
    if not b:
        return await update.callback_query.answer("⚠️ الكتاب غير موجود")
    years = [catalog.node(y)["name"] for y in b.get("years", []) if catalog.node(y)]
    text = (f"📕 <b>{esc(b['title'])}</b>\n"
            f"✍️ المؤلف: {esc(b.get('author') or '—')}\n"
            f"🗂️ القسم: {esc((library.cat(b['cat']) or {}).get('name', '—'))}\n"
            f"🎚️ المستوى: {library.LEVELS[b.get('level', '')]}\n"
            f"📌 مقترح لـ: {esc('، '.join(years) or '—')}\n"
            f"💾 {library.human_size(b.get('size'))} · 📥 {library.n_downloads(await library.downloads(b['id']))}"
            + ("" if _can_ask(b) else "\n<i>🤖 «اسأل عن الكتاب» غير متاح (ليس PDF أو أكبر من 18MB).</i>"))
    bid = b["id"]
    await safe_edit(update.callback_query.message, text, kb(
        [("✏️ العنوان", f"A:lbt:{bid}"), ("✍️ المؤلف", f"A:lbau:{bid}")],
        [(f"🎚️ المستوى: {library.LEVELS[b.get('level', '')]}", f"A:lbl:{bid}")],
        [("📌 اقتراحه لسنة", f"A:lby:{bid}"), ("📂 نقل لقسم", f"A:lbm:{bid}")],
        [("👁️ كما يراه الطالب", f"LB:b:{bid}"), ("🗑️ حذف", f"A:lbd:{bid}")],
        [("⬅️ القسم", f"A:lbc:{b['cat']}:0")]))


async def a_book_field(update, context, args, field):
    set_await(context, "a_lib_field", bid=args[0], field=field)
    label = "العنوان الجديد" if field == "title" else "اسم المؤلف (أو - لحذفه)"
    await safe_edit(update.callback_query.message, f"✍️ أرسل {label}:", kb([("❌ إلغاء", f"A:lbb:{args[0]}")]))


@on_await("a_lib_field", admin=True)
async def a_book_field_input(update: Update, context, state):
    await library.load()
    b = library.book(state["bid"])
    if not b:
        return await update.message.reply_text("⚠️ الكتاب غير موجود.")
    val = update.message.text.strip()
    if state["field"] == "author":
        val = "" if val in ("-", "—") else val[:120]
    else:
        val = val[:200] or b["title"]
    await library.update_book(b["id"], **{state["field"]: val})
    await update.message.reply_text(f"✅ حُفظ: <b>{esc(library.label(b))}</b>",
                                    reply_markup=kb([("📕 الكتاب", f"A:lbb:{b['id']}"),
                                                     ("🗂️ القسم", f"A:lbc:{b['cat']}:0")]))


async def a_book_level(update, context, args):
    await library.load()
    b = library.book(args[0])
    order = library.LEVEL_ORDER
    await library.update_book(b["id"], level=order[(order.index(b.get("level", "")) + 1) % len(order)])
    await a_book(update, context, args)


async def a_book_years(update, context, args):
    await library.load()
    b = library.book(args[0])
    rows = [[(("✅ " if y["id"] in b.get("years", []) else "▫️ ") + y["name"], f"A:lbyt:{b['id']}:{y['id']}")]
            for y in catalog.children("root")]
    rows.append([("⬅️ الكتاب", f"A:lbb:{b['id']}")])
    await safe_edit(update.callback_query.message,
                    f"📌 <b>اقتراح «{esc(b['title'])}»</b>\n\nيظهر الكتاب في «مقترح لسنتك» لطلاب السنوات المعلَّمة ✅:",
                    kb(*rows))


async def a_book_year_toggle(update, context, args):
    await library.load()
    await library.toggle_year(args[0], args[1])
    await a_book_years(update, context, args[:1])


async def a_book_move(update, context, args):
    await library.load()
    b = library.book(args[0])
    rows = [[(c["name"], f"A:lbmv:{b['id']}:{c['id']}")] for c in library.cats() if c["id"] != b["cat"]]
    rows.append([("❌ إلغاء", f"A:lbb:{b['id']}")])
    await safe_edit(update.callback_query.message, f"📂 إلى أي قسم ننقل «{esc(b['title'])}»؟", kb(*rows))


async def a_book_move_to(update, context, args):
    await library.load()
    await library.move_book(args[0], args[1])
    await update.callback_query.answer("✅ نُقل")
    await a_book(update, context, args[:1])


async def a_book_delete(update, context, args):
    await library.load()
    b = library.book(args[0])
    if not b:
        return await update.callback_query.answer("⚠️ غير موجود")
    await safe_edit(update.callback_query.message, f"🗑️ حذف «{esc(b['title'])}» من المكتبة؟",
                    kb([("✅ احذف", f"A:lbdok:{b['id']}"), ("❌ تراجع", f"A:lbb:{b['id']}")]))


async def a_book_delete_ok(update, context, args, quick=False):
    await library.load()
    b = await library.delete_book(args[0])
    upl = context.user_data.get("lupl")
    if upl and args[0] in upl["added"]:
        upl["added"].remove(args[0])
    if not b:
        return await update.callback_query.answer("⚠️ غير موجود")
    await _audit(update, f"حذف كتاباً من المكتبة: {b['title']}")
    if quick:
        return await safe_edit(update.callback_query.message, f"🗑️ حُذف: {esc(b['title'])}")
    await update.callback_query.answer("🗑️ حُذف")
    await a_cat(update, context, [b["cat"], "0"])


# ── وضع الرفع ──

def _upl_kb(upl):
    return kb([(f"🎚️ المستوى: {library.LEVELS[upl['level']]} (اضغط للتغيير)", "A:lbul")],
              [("✅ إنهاء", "A:lbud")])


def _upl_text(upl):
    return (f"📥 <b>رفع كتب إلى:</b> {esc(library.cat(upl['cat'])['name'])}\n"
            f"🎚️ مستوى ما ترفعه الآن: <b>{library.LEVELS[upl['level']]}</b>\n"
            f"✅ أُضيف: <b>{len(upl['added'])}</b>\n\n"
            "• اختر المستوى بالزر أدناه قبل الإرسال، وغيّره بين دفعة وأخرى.\n"
            "• أرسل ملفات الكتب الآن (PDF غالباً، ويمكن عدة ملفات دفعة واحدة).\n"
            "• اكتب في تعليق الملف: <code>العنوان — المؤلف</code>\n"
            "  أو سطرين: العنوان ثم المؤلف. بلا تعليق يؤخذ العنوان من اسم الملف.\n"
            "• اضغط ✅ إنهاء عند الانتهاء.")


async def a_upload_mode(update, context, args):
    await library.load()
    clear_await(context)
    context.user_data.pop("upl", None)
    upl = {"cat": args[0], "added": [], "level": "1"}
    context.user_data["lupl"] = upl
    await safe_edit(update.callback_query.message, _upl_text(upl), _upl_kb(upl))


async def a_upload_level(update, context, args):
    await library.load()
    upl = context.user_data.get("lupl")
    if not upl:
        return await update.callback_query.answer("وضع الرفع غير نشط")
    order = ["1", "2", "3", ""]
    upl["level"] = order[(order.index(upl.get("level", "1")) + 1) % len(order)]
    await safe_edit(update.callback_query.message, _upl_text(upl), _upl_kb(upl))


async def handle_upload(update: Update, context) -> bool:
    """يعالج رسالة المشرف في وضع رفع الكتب. يعيد True إن عالجها."""
    await library.load()
    upl = context.user_data.get("lupl")
    msg = update.effective_message
    if not upl or not library.cat(upl["cat"]):
        return False
    if not msg.document:
        await msg.reply_text("📥 أنت في وضع رفع الكتب: أرسل ملف الكتاب.", reply_markup=_upl_kb(upl))
        return True
    d = msg.document
    title, author = library.parse_caption(msg.caption or "")
    if not title:
        base = os.path.splitext(d.file_name or "")[0]
        title = " ".join(base.replace("_", " ").split())[:200] or "كتاب"
    bid = await library.add_book(upl["cat"], title, file_id=d.file_id, author=author, size=d.file_size or 0,
                                 by=update.effective_user.id, fname=d.file_name or "", level=upl.get("level", "1"))
    upl["added"].append(bid)
    await msg.reply_text(f"✅ #{len(upl['added'])} {library.LEVEL_ICON[upl.get('level', '1')]} <b>{esc(title)}</b>"
                         + (f" — {esc(author)}" if author else ""),
                         reply_markup=kb([("✏️ العنوان", f"A:lbt:{bid}"), ("✍️ المؤلف", f"A:lbau:{bid}"),
                                          ("🗑️", f"A:lbdq:{bid}")]))
    return True


async def a_upload_done(update, context, args):
    await library.load()
    upl = context.user_data.pop("lupl", None)
    if not upl or not upl["added"]:
        return await safe_edit(update.callback_query.message, "✅ أُغلق وضع الرفع (لم يُضَف شيء).",
                               kb([("🏛️ المكتبة", "A:lb")]))
    added = [b for b in upl["added"] if library.book(b)]
    await _audit(update, f"رفع {library.n_books(len(added))} إلى المكتبة ({library.cat(upl['cat'])['name']})")
    await safe_edit(update.callback_query.message,
                    f"✅ أُضيف {library.n_books(len(added), True)} إلى {esc(library.cat(upl['cat'])['name'])}.\n\n"
                    "<i>يمكنك ضبط المستوى أو اقتراح الكتاب لسنة معيّنة من بطاقته.</i>",
                    kb([("🗂️ القسم", f"A:lbc:{upl['cat']}:0"), ("🏛️ المكتبة", "A:lb")]))


ADMIN_SUBS = {
    "lb": a_lib, "lbc": a_cat, "lba": a_cat_add, "lbr": a_cat_rename,
    "lbup": lambda u, c, a: a_cat_move(u, c, a, -1), "lbdn": lambda u, c, a: a_cat_move(u, c, a, +1),
    "lbx": a_cat_delete, "lbxok": a_cat_delete_ok,
    "lbb": a_book, "lbt": lambda u, c, a: a_book_field(u, c, a, "title"),
    "lbau": lambda u, c, a: a_book_field(u, c, a, "author"),
    "lbl": a_book_level, "lby": a_book_years, "lbyt": a_book_year_toggle,
    "lbm": a_book_move, "lbmv": a_book_move_to,
    "lbd": a_book_delete, "lbdok": a_book_delete_ok,
    "lbdq": lambda u, c, a: a_book_delete_ok(u, c, a, quick=True),
    "lbu": a_upload_mode, "lbud": a_upload_done, "lbul": a_upload_level,
}

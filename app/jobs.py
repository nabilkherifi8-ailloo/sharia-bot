# ================================================================
#  jobs.py — المهام المجدولة (JobQueue)
#  ─────────────────────────────────────────────────────────────
#  • كل مهمة تُحجز بمفتاح في Redis (SET NX) فلا تُرسل مرتين حتى لو
#    عمل نسختان من البوت لحظة إعادة النشر على Render.
#  • الإرسال يحترم إعدادات الإشعارات لكل طالب.
# ================================================================

import logging
from datetime import time as dtime

from telegram.ext import Application, ContextTypes

from . import config, users, content, backup, catalog
from .storage import store
from .content_data import AZKAR_MORNING, AZKAR_EVENING
from .handlers.religious import ayah_of_day_text, dua_of_day_text
from .handlers.admin import send_bulk
from .ui import esc, kb

log = logging.getLogger(__name__)


async def _claim(key: str) -> bool:
    """يحجز المهمة لهذا اليوم. يعيد False إن نُفّذت مسبقاً."""
    try:
        r = await store.set(store.k("sent", users.today(), key), "1", ex=3 * 86400, nx=True)
        return r is not None
    except Exception as e:
        log.warning("claim %s failed: %s", key, e)
        return False


async def _daily(context: ContextTypes.DEFAULT_TYPE, key: str, text: str, markup=None):
    if not text or not await _claim(key):
        return
    targets = await users.audience(key)
    ok, fail, dead = await send_bulk(context.bot, targets, text=text,
                                     markup=markup or kb([("🏠 الرئيسية", "home")]))
    log.info("daily %s: ok=%s fail=%s dead=%s", key, ok, fail, dead)


async def job_morning(context):
    await _daily(context, "morning", AZKAR_MORNING,
                 kb([("📿 أذكار الصباح كاملة بالعدّاد", "AZR:m:0:0")], [("🏠 الرئيسية", "home")]))


async def job_evening(context):
    await _daily(context, "evening", AZKAR_EVENING,
                 kb([("📿 أذكار المساء كاملة بالعدّاد", "AZR:e:0:0")], [("🏠 الرئيسية", "home")]))


async def job_quran(context):
    """20:30 — تذكير من حدّد هدفاً للقرآن ولم يسجّل وردَه اليوم."""
    if not await _claim("quran"):
        return
    targets = await users.audience("quran")
    profs = await users.profiles_bulk(targets)
    for uid in targets:
        st = users.quran_status(profs.get(uid, {}))
        if not st["goal"] or st["done_today"]:
            continue
        extra = f"\n🔥 حافظ على سلسلتك: {st['streak']} يوماً" if st["streak"] else ""
        await send_bulk(context.bot, [uid],
                        text=f"📖 لم تسجّل وردك من القرآن اليوم ({st['goal']} صفحة).{extra}",
                        markup=kb([(f"✅ قرأت وردي ({st['goal']} ص)", f"QR:log:{st['goal']}")],
                                  [("📖 وردي", "QR:show")]))


async def job_minute(context):
    """كل دقيقة: تنبيهات الأذان والإعلانات المجدولة."""
    import time as _t
    from datetime import datetime
    from .handlers import religious
    now = datetime.now(config.TZ)
    hm = now.strftime("%H:%M")
    try:
        due = await religious.adhan_due(now)
        if due and await _claim(f"adhan:{hm}"):
            for uid, key, at, w, off in due:
                await send_bulk(context.bot, [uid], text=religious.adhan_text(key, at, w, off))
    except Exception:
        log.exception("adhan tick failed")
    try:
        for it in await content.sched_pop_due(int(_t.time())):
            targets = await users.audience(None, it.get("year"))
            ok, fail, dead = await send_bulk(context.bot, targets, copy_from=(it["chat"], it["mid"]))
            try:
                await context.bot.send_message(it["by"], f"✅ أُرسل إعلانك المجدول إلى <b>{ok}</b> طالباً"
                                                         + (f" (فشل {fail})" if fail else ""))
            except Exception:
                pass
    except Exception:
        log.exception("scheduled broadcast tick failed")


async def job_ayah(context):
    await _daily(context, "ayah", ayah_of_day_text())


async def job_dua(context):
    await _daily(context, "dua", dua_of_day_text())


async def _cal_section_text(name_part: str, title: str):
    cal = await content.calendar()
    for name, body in cal["sections"].items():
        if name_part in name:
            if not body or body.startswith("لم ي"):
                return None
            return f"{title}\n\n{esc(body)}"
    return None


async def job_wird(context):
    await _daily(context, "wird", await _cal_section_text("ورد", "📖 <b>ورد اليوم</b>"))


async def job_hadith(context):
    await _daily(context, "hadith", await _cal_section_text("حديث", "📜 <b>حديث اليوم</b>"))


async def job_exams(context):
    """تذكير قبل الامتحان بأسبوع وبيوم."""
    if not await _claim("exams"):
        return
    for e in await content.upcoming_exams():
        if e["days"] not in (7, 1):
            continue
        when = "غداً ‼️" if e["days"] == 1 else "بعد أسبوع"
        text = (f"⏳ <b>تذكير بامتحان</b>\n\n📝 <b>{esc(e['title'])}</b>\n📅 {e['date']} — {when}\n\n"
                "وفّقك الله 🌿")
        year = e.get("year") if catalog.node(e.get("year")) else None
        targets = await users.audience("exams", year)
        await send_bulk(context.bot, targets, text=text, markup=kb([("📚 دروسي", "N:root"), ("🏠 الرئيسية", "home")]))


async def job_timetable(context):
    """07:15 — محاضرات اليوم لكل طالب حسب تخصصه."""
    if not await _claim("timetable"):
        return
    from .handlers.student import lecture_line
    tt = await content.timetable_all()
    if not tt:
        return
    d = content.today_index()
    targets = await users.audience("timetable")
    profs = await users.profiles_bulk(targets)
    groups: dict[str, list[int]] = {}
    for uid in targets:
        p = profs.get(uid, {})
        for nid in (p.get("spec"), p.get("year")):
            if nid and tt.get(nid):
                groups.setdefault(nid, []).append(uid)
                break
    for nid, uids in groups.items():
        today = [e for e in tt[nid] if e["day"] == d]
        if not today:
            continue
        text = (f"📅 <b>محاضرات اليوم — {content.DAYS[d]}</b>\n\n"
                + "\n".join(lecture_line(e) for e in today) + "\n\nيومك مبارك 🌿")
        await send_bulk(context.bot, uids, text=text,
                        markup=kb([("📅 الجدول", "TT:t"), ("🏠 الرئيسية", "home")]))


async def job_review(context):
    """18:30 — تذكير من لديه أسئلة مستحقة للمراجعة."""
    if not await _claim("review"):
        return
    import time as _t
    targets = await users.audience("review")
    if not targets:
        return
    now = int(_t.time())
    res = await store.pipe([["ZCOUNT", users.K_REVIEW(u), "-inf", now] for u in targets])
    for uid, n in zip(targets, res):
        n = int(n or 0)
        if n < 1:
            continue
        await send_bulk(context.bot, [uid],
                        text=f"🔁 لديك <b>{n}</b> سؤالاً أخطأت فيه سابقاً حان وقت مراجعته.\n"
                             "دقيقتان تكفيان لتثبيته 💪",
                        markup=kb([("🔁 راجع الآن", "Q:go:r")]))


async def job_weekly(context):
    """السبت 20:00 — إعلان نتائج تحدي الأسبوع."""
    if not await _claim("weekly"):
        return
    top = await users.weekly_board(3)
    if not top:
        return
    profs = await users.profiles_bulk([u for u, _ in top])
    medals = ["🥇", "🥈", "🥉"]
    lines = ["🏆 <b>نتائج تحدي الأسبوع</b>\n"]
    for i, (u, s) in enumerate(top):
        lines.append(f"{medals[i]} {esc(users.display_name(profs.get(int(u), {}), 'طالب'))} — <b>{int(s)}</b> نقطة")
    lines.append("\nمبارك للفائزين 🎉 — تحدٍّ جديد يبدأ غداً الأحد، فكن منهم!")
    await send_bulk(context.bot, await users.audience("weekly"), text="\n".join(lines),
                    markup=kb([("📝 ابدأ الآن", "Q:menu")]))


async def job_backup(context):
    if not await _claim("backup"):
        return
    try:
        bio, name, st = await backup.dump_file()
        await context.bot.send_document(
            config.ADMIN_CHAT_ID, bio, filename=name,
            caption=f"💾 النسخة الاحتياطية الأسبوعية — {st['keys']} مفتاحاً، {st['size_kb']} KB\n"
                    "احتفظوا بها؛ تُستعمل من /admin ← 💾 ← استرجاع.")
    except Exception as e:
        log.exception("weekly backup failed")
        try:
            await context.bot.send_message(config.ADMIN_CHAT_ID, f"⚠️ فشل النسخ الاحتياطي الأسبوعي: {esc(str(e)[:300])}")
        except Exception:
            pass


def schedule(app: Application):
    jq = app.job_queue
    tz = config.TZ
    daily = [
        (job_morning, 7, 0), (job_timetable, 7, 15), (job_ayah, 8, 0), (job_wird, 10, 0),
        (job_evening, 17, 0), (job_review, 18, 30), (job_exams, 19, 0), (job_hadith, 20, 0),
        (job_quran, 20, 30), (job_dua, 21, 0),
    ]
    for fn, h, m in daily:
        jq.run_daily(fn, time=dtime(h, m, tzinfo=tz), name=fn.__name__)
    # الجمعة 03:00 (في PTB: 0=الأحد ... 5=الجمعة)
    jq.run_daily(job_backup, time=dtime(3, 0, tzinfo=tz), days=(5,), name="job_backup")
    # السبت 20:00 (6 = السبت)
    jq.run_daily(job_weekly, time=dtime(20, 0, tzinfo=tz), days=(6,), name="job_weekly")
    # كل دقيقة، عند الثانية 5 تقريباً
    jq.run_repeating(job_minute, interval=60, first=5, name="job_minute")

# ================================================================
#  handlers/religious.py — مواقيت الصلاة، الأذكار، آية ودعاء اليوم
# ================================================================

import logging
from datetime import datetime

import httpx
from telegram import Update

from .. import users, config
from ..content_data import WILAYAS, AYAT_YAWM, ADYIA_YAWM, AZKAR_FULL
from ..common import set_await, on_await
from ..ui import esc, kb, pairs, safe_edit, progress_bar

log = logging.getLogger(__name__)

# 19 = وزارة الشؤون الدينية الجزائرية في Aladhan (قابل للتغيير من Render)
PRAYER_METHOD = config.clean_env("PRAYER_METHOD", "19")
FALLBACK_METHOD = "3"  # رابطة العالم الإسلامي (الفجر 18°)

PRAYERS = [("Fajr", "🌅 الفجر"), ("Sunrise", "🌄 الشروق"), ("Dhuhr", "☀️ الظهر"),
           ("Asr", "🌤️ العصر"), ("Maghrib", "🌇 المغرب"), ("Isha", "🌙 العشاء")]

_cache: dict[tuple, dict] = {}
_http: httpx.AsyncClient | None = None


def _client():
    global _http
    if _http is None:
        _http = httpx.AsyncClient(timeout=12)
    return _http


async def fetch_times(idx: int):
    today = datetime.now(config.TZ).strftime("%d-%m-%Y")
    key = (idx, today)
    if key in _cache:
        return _cache[key]
    _, lat, lon = WILAYAS[idx]
    for method in (PRAYER_METHOD, FALLBACK_METHOD):
        try:
            r = await _client().get(
                f"https://api.aladhan.com/v1/timings/{today}",
                params={"latitude": lat, "longitude": lon, "method": method,
                        "timezonestring": "Africa/Algiers"})
            j = r.json()
            if r.status_code == 200 and j.get("code") == 200:
                data = j["data"]
                if len(_cache) > 300:
                    _cache.clear()
                _cache[key] = data
                return data
            log.warning("aladhan method %s: %s", method, j.get("data"))
        except Exception as e:
            log.warning("aladhan error: %s", e)
    return None


def _next_prayer(timings: dict):
    now = datetime.now(config.TZ)
    for k, label in PRAYERS:
        if k == "Sunrise":
            continue
        hh, mm = timings[k][:5].split(":")
        t = now.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
        if t > now:
            mins = int((t - now).total_seconds() // 60)
            return label, mins
    return None, None


def _wilaya_picker(prefix="PR:w:"):
    btns = [(f"{i + 1:02d} {w[0]}", f"{prefix}{i}") for i, w in enumerate(WILAYAS)]
    rows = pairs(btns, 3)
    rows.append([("🏠 الرئيسية", "home")])
    return kb(*rows)


async def prayer(update: Update, context, args):
    q = update.callback_query
    uid = update.effective_user.id
    sub = args[0] if args else "show"

    if sub == "c":
        return await safe_edit(q.message, "🕌 <b>اختر الولاية:</b>", _wilaya_picker())

    if sub == "al":
        prof = await users.profile(uid)
        if prof.get("wilaya") in (None, ""):
            return await q.answer("حدّد ولايتك أولاً.", show_alert=True)
        cur = prof.get("adhan")
        opts = [("off", "🔕 بدون تنبيه")] + [(str(o), "🔔 عند الأذان" if o == 0 else f"🔔 قبل الأذان بـ {o} دقائق")
                                            for o in users.ADHAN_OFFSETS]
        rows = [[(("✅ " if (cur in (None, "") and k == "off") or str(cur) == k else "") + label, f"PR:as:{k}")]
                for k, label in opts]
        rows.append([("⬅️ رجوع", "PR:show")])
        return await safe_edit(q.message,
                               f"🔔 <b>تنبيه الأذان</b> — {esc(WILAYAS[int(prof['wilaya'])][0])}\n\n"
                               "يصلك تنبيه للصلوات الخمس حسب مواقيت ولايتك:", kb(*rows))

    if sub == "as":
        val = args[1]
        await users.set_adhan(uid, None if val == "off" else int(val))
        await q.answer("🔕 أُوقف التنبيه" if val == "off" else "🔔 فُعّل التنبيه")
        sub = "show"

    if sub == "w":
        idx = int(args[1])
        prof = await users.profile(uid)
        if prof.get("wilaya") in (None, ""):
            await users.set_profile(uid, wilaya=idx)
    else:
        prof = await users.profile(uid)
        w = prof.get("wilaya")
        if w in (None, "") or not str(w).isdigit():
            return await safe_edit(q.message, "🕌 <b>اختر ولايتك:</b>\n<i>(ستُحفظ لاحقاً تلقائياً)</i>",
                                   _wilaya_picker())
        idx = int(w)

    if not (0 <= idx < len(WILAYAS)):
        return await safe_edit(q.message, "🕌 اختر الولاية:", _wilaya_picker())

    await safe_edit(q.message, "⏳ جاري جلب المواقيت...")
    data = await fetch_times(idx)
    if not data:
        return await safe_edit(q.message, "⚠️ تعذّر جلب المواقيت الآن، حاول بعد قليل.",
                               kb([("🔄 إعادة المحاولة", f"PR:w:{idx}"), ("🏠 الرئيسية", "home")]))
    t = data["timings"]
    hijri = data.get("date", {}).get("hijri", {})
    hdate = f"{hijri.get('day', '')} {hijri.get('month', {}).get('ar', '')} {hijri.get('year', '')}هـ".strip()
    greg = datetime.now(config.TZ).strftime("%Y-%m-%d")
    lines = [f"🕌 <b>مواقيت الصلاة — {esc(WILAYAS[idx][0])}</b>",
             f"📅 {greg}  ·  {esc(hdate)}\n"]
    for k, label in PRAYERS:
        lines.append(f"{label}: <code>{t[k][:5]}</code>")
    nxt, mins = _next_prayer(t)
    if nxt:
        h, m = divmod(mins, 60)
        left = (f"{h} سا و{m} د" if h else f"{m} دقيقة")
        lines.append(f"\n⏱️ {nxt.split()[-1]} بعد <b>{left}</b>")
    prof = await users.profile(uid)
    al = prof.get("adhan")
    al_label = ("🔕 تنبيه الأذان: موقوف" if al in (None, "") else
                f"🔔 تنبيه الأذان: {'عند الأذان' if str(al) == '0' else f'قبله بـ {al} د'}")
    await safe_edit(q.message, "\n".join(lines), kb(
        [(al_label, "PR:al")],
        [("🔄 تحديث", f"PR:w:{idx}"), ("📍 ولاية أخرى", "PR:c")],
        [("🏠 الرئيسية", "home")]))


# ────────────────────────────────────────────────────────────────
#  آية ودعاء اليوم
# ────────────────────────────────────────────────────────────────

def ayah_of_day_text():
    a = AYAT_YAWM[datetime.now(config.TZ).timetuple().tm_yday % len(AYAT_YAWM)]
    return (f"📖 <b>آية اليوم</b>\n\n{a['text']}\n\n﴿{a['ref']}﴾"
            + (f"\n<i>{a['note']}</i>" if a["note"] else ""))


def dua_of_day_text():
    d = ADYIA_YAWM[datetime.now(config.TZ).timetuple().tm_yday % len(ADYIA_YAWM)]
    return f"🤲 <b>دعاء اليوم — {d['title']}</b>\n\n{d['text']}\n\n<i>رواه {d['src']}</i>"


async def ayah(update: Update, context, args):
    await safe_edit(update.callback_query.message, ayah_of_day_text() + "\n\n──────────\n\n" + dua_of_day_text(),
                    kb([("🏠 الرئيسية", "home")]))


async def dua(update: Update, context, args):
    await safe_edit(update.callback_query.message, dua_of_day_text(), kb([("🏠 الرئيسية", "home")]))


# ────────────────────────────────────────────────────────────────
#  الأذكار وعداد التسبيح (الحالة داخل الزر نفسه — بلا تخزين)
# ────────────────────────────────────────────────────────────────

async def azkar(update: Update, context, args):
    q = update.callback_query
    sub = args[0] if args else "menu"
    if sub in ("m", "e"):  # توافق مع الأزرار القديمة
        return await azkar_step(update, context, [sub, "0", "0"])
    prof = await users.profile(update.effective_user.id)
    done_m = " ✅" if prof.get("azkar_m") == users.today() else ""
    done_e = " ✅" if prof.get("azkar_e") == users.today() else ""
    await safe_edit(q.message, "📿 <b>الأذكار</b>\nذكراً ذكراً مع العدّاد ومصدر كل ذكر:", kb(
        [(f"🌿 أذكار الصباح{done_m}", "AZR:m:0:0"), (f"🌙 أذكار المساء{done_e}", "AZR:e:0:0")],
        [("📿 تسبيح بعد الصلاة", "DH:0:0:0")],
        [("🏠 الرئيسية", "home")]))


async def azkar_step(update: Update, context, args):
    """AZR:<m|e>:<رقم الذكر>:<العدد الحالي> — الحالة كلها في الزر، بلا تخزين."""
    q = update.callback_query
    which = args[0] if args and args[0] in ("m", "e") else "m"
    items = AZKAR_FULL[which]
    i = int(args[1]) if len(args) > 1 else 0
    c = int(args[2]) if len(args) > 2 else 0
    title = "🌿 أذكار الصباح" if which == "m" else "🌙 أذكار المساء"
    if i < len(items) and c >= items[i]["n"]:
        i, c = i + 1, 0
    if i >= len(items):
        await users.mark_azkar(update.effective_user.id, which)
        return await safe_edit(q.message,
                               f"{title}\n\n✅ <b>أتممت {'أذكار الصباح' if which == 'm' else 'أذكار المساء'}</b>\n"
                               "تقبّل الله منك، وحفظك في يومك 🌿",
                               kb([("📿 الأذكار", "AZ:menu"), ("🏠 الرئيسية", "home")]))
    it = items[i]
    n = it["n"]
    progress = f"{i + 1}/{len(items)}"
    text = (f"{title}  ·  {progress}\n\n{it['t']}\n\n"
            f"<i>{it['src']}</i>" + (f"\n🔁 <b>{n} مرات</b>" if n > 1 else ""))
    press = (f"📿 اضغط عند كل مرة  ({c}/{n})" if n > 1 else "✅ قرأته")
    await safe_edit(q.message, text, kb(
        [(press, f"AZR:{which}:{i}:{c + 1}")],
        [("⏭️ التالي", f"AZR:{which}:{i + 1}:0"), ("✖️ إنهاء", "AZ:menu")]))


TASBIH = [("سبحان الله", 33), ("الحمد لله", 33), ("الله أكبر", 33)]


async def dhikr(update: Update, context, args):
    q = update.callback_query
    c = [int(x) for x in args[:3]] if len(args) >= 3 else [0, 0, 0]
    if len(args) == 4:
        i = int(args[3])
        if c[i] < TASBIH[i][1]:
            c[i] += 1
    done = all(c[i] >= TASBIH[i][1] for i in range(3))
    if done:
        return await safe_edit(
            q.message,
            "📿 <b>اكتمل التسبيح</b> ✅\n\nقل تمام المائة: <b>لا إله إلا الله وحده لا شريك له، "
            "له الملك وله الحمد وهو على كل شيء قدير</b>\n<i>«غُفرت خطاياه وإن كانت مثل زبد البحر» — مسلم</i>",
            kb([("🔄 من جديد", "DH:0:0:0"), ("🏠 الرئيسية", "home")]))
    rows = []
    for i, (label, target) in enumerate(TASBIH):
        mark = " ✅" if c[i] >= target else ""
        rows.append([(f"{label}  {c[i]}/{target}{mark}", f"DH:{c[0]}:{c[1]}:{c[2]}:{i}")])
    rows.append([("🔄 تصفير", "DH:0:0:0"), ("🏠 الرئيسية", "home")])
    await safe_edit(q.message, "📿 <b>التسبيح بعد الصلاة</b>\nاضغط على الذكر لعدّه:", kb(*rows))


# ────────────────────────────────────────────────────────────────
#  وردي من القرآن
# ────────────────────────────────────────────────────────────────

GOALS = [(1, "صفحة"), (2, "صفحتان"), (4, "4 صفحات"), (5, "5 صفحات"), (10, "نصف جزء"), (20, "جزء")]


def _juz(page: int) -> int:
    return min(30, page // 20 + 1)


async def quran_view(update: Update, context, args):
    q = update.callback_query
    uid = update.effective_user.id
    sub = args[0] if args else "show"

    if sub == "goal":
        rows = pairs([(label, f"QR:g:{n}") for n, label in GOALS], 3)
        rows.append([("⬅️ رجوع", "QR:show")])
        return await safe_edit(q.message, "🎯 <b>كم تقرأ يومياً؟</b>\n<i>الختمة 604 صفحات — جزء يومياً = ختمة في الشهر</i>",
                               kb(*rows))
    if sub == "g":
        await users.set_profile(uid, qr_goal=int(args[1]))
        await q.answer("✅ حُفظ هدفك")
    if sub == "log":
        st = await users.quran_log(uid, int(args[1]))
        msg = f"✅ سُجّل: {args[1]} صفحة"
        if st["finished"]:
            msg = "🎉 ختمت القرآن! تقبّل الله منك"
        await q.answer(msg, show_alert=st["finished"])
    if sub == "other":
        set_await(context, "quran_pages")
        return await safe_edit(q.message, "✍️ كم صفحة قرأت؟ (اكتب رقماً)", kb([("❌ إلغاء", "QR:show")]))
    if sub == "pos":
        set_await(context, "quran_pos")
        return await safe_edit(q.message, "📍 اكتب رقم الصفحة التي وصلت إليها في المصحف (1–604):",
                               kb([("❌ إلغاء", "QR:show")]))

    text, markup = await _quran_screen(uid)
    await safe_edit(q.message, text, markup)


async def _quran_screen(uid):
    st = users.quran_status(await users.profile(uid))
    pct = round(st["page"] * 100 / users.MUSHAF_PAGES)
    lines = ["📖 <b>وردي من القرآن</b>\n"]
    if not st["goal"]:
        lines.append("حدّد هدفك اليومي لتبدأ، وسأتابع معك التقدّم نحو الختمة 🌿")
        return "\n".join(lines), kb([("🎯 حدّد هدفي اليومي", "QR:goal")], [("🏠 الرئيسية", "home")])
    lines.append(f"🎯 الهدف اليومي: <b>{st['goal']}</b> صفحة")
    lines.append(f"📍 وصلت إلى: صفحة <b>{st['page']}</b> (الجزء {_juz(st['page'])})")
    lines.append(f"{progress_bar(pct)} {pct}% من الختمة")
    if st["khatma"]:
        lines.append(f"🏆 الختمات: <b>{st['khatma']}</b>")
    lines.append(f"🔥 أيام متتالية: <b>{st['streak']}</b> (الأفضل {st['best']})")
    if st["done_today"]:
        lines.append(f"\n✅ قرأت اليوم <b>{st['today']}</b> صفحة" + (" — أتممت وردك 🌟" if st["today"] >= st["goal"] else ""))
    else:
        lines.append("\n⏳ لم تسجّل وردك اليوم بعد")
    left = users.MUSHAF_PAGES - st["page"]
    lines.append(f"<i>باقي على الختمة {left} صفحة ≈ {-(-left // st['goal'])} يوماً</i>")
    return "\n".join(lines), kb(
        [(f"✅ قرأت وردي ({st['goal']} ص)", f"QR:log:{st['goal']}")],
        [("✍️ عدد آخر", "QR:other"), ("📍 حدّد موضعي", "QR:pos")],
        [("🎯 تغيير الهدف", "QR:goal"), ("🏠 الرئيسية", "home")])


@on_await("quran_pages")
async def quran_pages_input(update: Update, context, state):
    t = update.message.text.strip()
    if not t.isdigit() or not 1 <= int(t) <= 604:
        set_await(context, "quran_pages")
        return await update.message.reply_text("⚠️ اكتب رقماً بين 1 و604:")
    st = await users.quran_log(update.effective_user.id, int(t))
    pre = "🎉 <b>ختمت القرآن! تقبّل الله منك</b>\n\n" if st["finished"] else f"✅ سُجّل: {t} صفحة\n\n"
    text, markup = await _quran_screen(update.effective_user.id)
    await update.message.reply_text(pre + text, reply_markup=markup)


@on_await("quran_pos")
async def quran_pos_input(update: Update, context, state):
    t = update.message.text.strip()
    if not t.isdigit() or not 1 <= int(t) <= 604:
        set_await(context, "quran_pos")
        return await update.message.reply_text("⚠️ اكتب رقم صفحة بين 1 و604:")
    await users.set_profile(update.effective_user.id, qr_page=int(t))
    text, markup = await _quran_screen(update.effective_user.id)
    await update.message.reply_text("✅ حُدّد موضعك.\n\n" + text, reply_markup=markup)


# ────────────────────────────────────────────────────────────────
#  تنبيهات الأذان (تُستدعى كل دقيقة من jobs)
# ────────────────────────────────────────────────────────────────

PRAYER_NAMES = {"Fajr": "الفجر", "Dhuhr": "الظهر", "Asr": "العصر", "Maghrib": "المغرب", "Isha": "العشاء"}
_adhan_plan = {"day": None, "slots": {}, "built_at": 0}


async def build_adhan_plan():
    """{"HH:MM": [(uid, prayer_key, adhan_time, wilaya_idx, offset)]} لليوم الحالي."""
    import time as _t
    from datetime import timedelta
    subs = sorted(await users.adhan_subs())
    profs = await users.profiles_bulk(subs)
    slots, failed = {}, False
    today = datetime.now(config.TZ)
    times_by_w = {}
    for uid in subs:
        p = profs.get(uid, {})
        w, off = p.get("wilaya"), p.get("adhan")
        if w in (None, "") or off in (None, "") or not str(w).isdigit():
            continue
        w, off = int(w), int(off)
        if w not in times_by_w:
            data = await fetch_times(w)
            if not data:
                failed = True
            times_by_w[w] = data["timings"] if data else None
        t = times_by_w[w]
        if not t:
            continue
        for key in PRAYER_NAMES:
            hh, mm = t[key][:5].split(":")
            at = today.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0) - timedelta(minutes=off)
            slots.setdefault(at.strftime("%H:%M"), []).append((uid, key, t[key][:5], w, off))
    _adhan_plan.update(day=today.date().isoformat(), slots=slots, built_at=_t.time(),
                       retry=failed)
    users.adhan_dirty = False
    return slots


async def adhan_due(now=None) -> list:
    import time as _t
    now = now or datetime.now(config.TZ)
    if (users.adhan_dirty or _adhan_plan["day"] != now.date().isoformat()
            or (_adhan_plan.get("retry") and _t.time() - _adhan_plan["built_at"] > 600)):
        await build_adhan_plan()
    return _adhan_plan["slots"].get(now.strftime("%H:%M"), [])


def adhan_text(key, at, w, off):
    name = PRAYER_NAMES[key]
    if off == 0:
        return f"🕌 <b>حان الآن وقت صلاة {name}</b> ({at})\n📍 {esc(WILAYAS[w][0])}"
    return f"🕌 بعد <b>{off} دقائق</b>: أذان <b>{name}</b> ({at})\n📍 {esc(WILAYAS[w][0])}"


ROUTES = {"PR": prayer, "AY": ayah, "DU": dua, "AZ": azkar, "AZR": azkar_step, "DH": dhikr,
          "QR": quran_view}

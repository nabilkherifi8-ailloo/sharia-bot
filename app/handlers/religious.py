# ================================================================
#  handlers/religious.py — مواقيت الصلاة، الأذكار، آية ودعاء اليوم
# ================================================================

import logging
from datetime import datetime

import httpx
from telegram import Update

from .. import users, config
from ..content_data import WILAYAS, AYAT_YAWM, ADYIA_YAWM, AZKAR_MORNING, AZKAR_EVENING
from ..ui import esc, kb, pairs, safe_edit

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
    await safe_edit(q.message, "\n".join(lines), kb(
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
    await safe_edit(update.callback_query.message, ayah_of_day_text(), kb([("🏠 الرئيسية", "home")]))


async def dua(update: Update, context, args):
    await safe_edit(update.callback_query.message, dua_of_day_text(), kb([("🏠 الرئيسية", "home")]))


# ────────────────────────────────────────────────────────────────
#  الأذكار وعداد التسبيح (الحالة داخل الزر نفسه — بلا تخزين)
# ────────────────────────────────────────────────────────────────

async def azkar(update: Update, context, args):
    q = update.callback_query
    sub = args[0] if args else "menu"
    if sub == "m":
        return await safe_edit(q.message, AZKAR_MORNING, kb([("⬅️ رجوع", "AZ:menu"), ("🏠 الرئيسية", "home")]))
    if sub == "e":
        return await safe_edit(q.message, AZKAR_EVENING, kb([("⬅️ رجوع", "AZ:menu"), ("🏠 الرئيسية", "home")]))
    await safe_edit(q.message, "📿 <b>الأذكار</b>", kb(
        [("🌿 أذكار الصباح", "AZ:m"), ("🌙 أذكار المساء", "AZ:e")],
        [("📿 تسبيح بعد الصلاة", "DH:0:0:0")],
        [("🏠 الرئيسية", "home")]))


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


ROUTES = {"PR": prayer, "AY": ayah, "DU": dua, "AZ": azkar, "DH": dhikr}

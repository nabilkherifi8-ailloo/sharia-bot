# ================================================================
#  users.py — الطلاب: التسجيل، الملف، التفضيلات، النقاط، المفضلة
# ================================================================

import json
import time
import logging
from datetime import datetime, timedelta

from .storage import store
from . import config

log = logging.getLogger(__name__)

# الإشعارات التي يمكن للطالب إيقافها
NOTIF_TYPES = {
    "morning": "🌿 أذكار الصباح (07:00)",
    "ayah": "📖 آية اليوم (08:00)",
    "wird": "📖 ورد اليوم (10:00)",
    "evening": "🌙 أذكار المساء (17:00)",
    "hadith": "📜 حديث اليوم (20:00)",
    "dua": "🤲 دعاء اليوم (21:00)",
    "lessons": "📚 الدروس الجديدة",
    "exams": "⏳ تذكير الامتحانات",
    "timetable": "📅 محاضرات اليوم (07:15)",
    "review": "🔁 تذكير مراجعة الأخطاء (18:30)",
    "weekly": "🏆 نتائج التحدي الأسبوعي",
    "quran": "📖 تذكير وردي من القرآن (20:30)",
}

ACHIEVEMENTS = [
    (10, "🥉 مجتهد"),
    (25, "🥈 متفوق"),
    (50, "🥇 نجم الشريعة"),
    (100, "🏅 حافظ"),
    (200, "🌟 علامة"),
    (500, "👑 إمام"),
]

# ذاكرة مؤقتة لتقليل نداءات قاعدة البيانات
_known_users: set[int] | None = None
_seen_today: dict[str, set] = {}
_admins_cache: set[int] | None = None


def K_USERS(): return store.k("users")
def K_USER(uid): return store.k("user", uid)
def K_POINTS(): return store.k("points")
def K_FAV(uid): return store.k("fav", uid)
def K_RECENT(uid): return store.k("recent", uid)
def K_LIKES(lid): return store.k("likes", lid)
def K_DL(): return store.k("downloads")
def K_NOTES(uid): return store.k("notes", uid)
def K_ADMINS(): return store.k("admins")
def K_ROLES(): return store.k("roles")
def K_DAU(day): return store.k("dau", day)
def K_WPTS(week): return store.k("wpts", week)
def K_REVIEW(uid): return store.k("review", uid)
def K_ADHAN(): return store.k("adhan", "subs")
def K_RBOX(uid): return store.k("rbox", uid)


def today() -> str:
    return datetime.now(config.TZ).date().isoformat()


# ────────────────────────────────────────────────────────────────
#  التسجيل والنشاط
# ────────────────────────────────────────────────────────────────

async def all_users() -> set[int]:
    global _known_users
    if _known_users is None:
        _known_users = {int(x) for x in await store.smembers(K_USERS())}
    return set(_known_users)


async def touch(uid: int, tg_name: str = "", private: bool = True):
    """يُستدعى مع كل تحديث: يسجّل الطالب ونشاطه اليومي — مرة واحدة يومياً فقط."""
    day = today()
    seen = _seen_today.setdefault(day, set())
    if uid in seen:
        return
    if len(_seen_today) > 2:
        for d in list(_seen_today):
            if d != day:
                _seen_today.pop(d, None)
    seen.add(uid)
    users = await all_users()
    cmds = [["SADD", K_DAU(day), uid], ["EXPIRE", K_DAU(day), 40 * 86400]]
    if private and uid not in users:
        _known_users.add(uid)
        cmds += [["SADD", K_USERS(), uid],
                 ["HSET", K_USER(uid), "joined", int(time.time())]]
    if tg_name:
        cmds.append(["HSET", K_USER(uid), "tg_name", tg_name[:64], "last_seen", int(time.time())])
    try:
        await store.pipe(cmds)
    except Exception as e:
        log.warning("touch failed: %s", e)


async def remove_users(uids):
    global _known_users
    uids = [int(u) for u in uids]
    if not uids:
        return
    await store.srem(K_USERS(), *uids)
    if _known_users is not None:
        _known_users -= set(uids)


async def add_user(uid: int):
    if uid not in await all_users():
        _known_users.add(uid)
        await store.sadd(K_USERS(), uid)


async def dau(day=None) -> int:
    return await store.scard(K_DAU(day or today()))


async def active_in_days(days: int) -> int:
    from datetime import timedelta
    base = datetime.now(config.TZ).date()
    keys = [K_DAU((base - timedelta(days=i)).isoformat()) for i in range(days)]
    res = await store.pipe([["SMEMBERS", k] for k in keys])
    s = set()
    for r in res:
        s.update(r or [])
    return len(s)


# ────────────────────────────────────────────────────────────────
#  الملف الشخصي والتفضيلات
# ────────────────────────────────────────────────────────────────

async def profile(uid: int) -> dict:
    return await store.hgetall(K_USER(uid))


async def set_profile(uid: int, **fields):
    await store.hset(K_USER(uid), {k: ("" if v is None else v) for k, v in fields.items()})


def display_name(prof: dict, fallback="طالب") -> str:
    return prof.get("name") or prof.get("tg_name") or fallback


def muted(prof: dict) -> set:
    try:
        return set(json.loads(prof.get("mute") or "[]"))
    except Exception:
        return set()


async def toggle_mute(uid: int, key: str) -> bool:
    """يعيد True إن أصبح الإشعار مُفعّلاً."""
    prof = await profile(uid)
    m = muted(prof)
    if key in m:
        m.discard(key); enabled = True
    else:
        m.add(key); enabled = False
    await set_profile(uid, mute=json.dumps(sorted(m)))
    return enabled


async def audience(notif_key: str | None = None, year_id: str | None = None) -> list[int]:
    """قائمة المستلمين: كل الطلاب، مع استبعاد من أوقف هذا الإشعار،
    وإن حُدّدت سنة فطلابها + من لم يحدّد سنته بعد."""
    users = sorted(await all_users())
    if not notif_key and not year_id:
        return users
    res = await store.pipe([["HGETALL", K_USER(u)] for u in users]) if users else []
    out = []
    for uid, raw in zip(users, res):
        prof = _flat_to_dict(raw)
        if notif_key and notif_key in muted(prof):
            continue
        if year_id and prof.get("year") and prof.get("year") != year_id:
            continue
        out.append(uid)
    return out


def _flat_to_dict(raw):
    if isinstance(raw, dict):
        return raw
    raw = raw or []
    return {raw[i]: raw[i + 1] for i in range(0, len(raw), 2)}


async def profiles_bulk(uids) -> dict[int, dict]:
    uids = list(uids)
    if not uids:
        return {}
    res = await store.pipe([["HGETALL", K_USER(u)] for u in uids])
    return {int(u): _flat_to_dict(r) for u, r in zip(uids, res)}


# ────────────────────────────────────────────────────────────────
#  النقاط والإنجازات
# ────────────────────────────────────────────────────────────────

async def add_points(uid: int, pts: int) -> tuple[int, list[str]]:
    total = int(await store.zincrby(K_POINTS(), pts, uid))
    prof = await profile(uid)
    try:
        badges = set(json.loads(prof.get("badges") or "[]"))
    except Exception:
        badges = set()
    new = [b for thr, b in ACHIEVEMENTS if total >= thr and b not in badges]
    if new:
        badges.update(new)
        await set_profile(uid, badges=json.dumps(sorted(badges), ensure_ascii=False))
    return total, new


def week_key(day=None) -> str:
    """مفتاح الأسبوع الدراسي: تاريخ يوم الأحد الذي بدأ به."""
    d = day or datetime.now(config.TZ).date()
    start = d - timedelta(days=(d.weekday() + 1) % 7)
    return start.isoformat()


async def record_answer(uid: int, right: bool, pts: int) -> dict:
    """يسجّل إجابة: النقاط الكلية والأسبوعية، الإحصاءات، وسلسلة الأيام.
    يعيد {"total", "new_badges", "streak", "streak_up"}."""
    wk = K_WPTS(week_key())
    cmds = [["HINCRBY", K_USER(uid), "q_total", 1]]
    if right:
        cmds += [["HINCRBY", K_USER(uid), "q_right", 1],
                 ["ZINCRBY", wk, pts, uid], ["EXPIRE", wk, 60 * 86400]]
    await store.pipe(cmds)
    total, new = (await add_points(uid, pts)) if right and pts else (await points_of(uid), [])

    # سلسلة الأيام المتتالية (تُحسب بأي إجابة، صحيحة أو خاطئة)
    prof = await profile(uid)
    d = datetime.now(config.TZ).date()
    last = prof.get("streak_day")
    streak = int(prof.get("streak") or 0)
    up = False
    if last != d.isoformat():
        streak = streak + 1 if last == (d - timedelta(days=1)).isoformat() else 1
        best = max(streak, int(prof.get("streak_best") or 0))
        await set_profile(uid, streak=streak, streak_day=d.isoformat(), streak_best=best)
        up = True
    return {"total": total, "new_badges": new, "streak": streak, "streak_up": up}


def current_streak(prof: dict) -> int:
    """السلسلة تبقى قائمة إن أجاب اليوم أو أمس، وإلا فهي صفر."""
    d = datetime.now(config.TZ).date()
    if prof.get("streak_day") in (d.isoformat(), (d - timedelta(days=1)).isoformat()):
        return int(prof.get("streak") or 0)
    return 0


async def weekly_board(n=10, week=None):
    return await store.zrevrange_withscores(K_WPTS(week or week_key()), 0, n - 1)


async def weekly_points(uid, week=None) -> int:
    return int(await store.zscore(K_WPTS(week or week_key()), uid) or 0)


# ────────────────────────────────────────────────────────────────
#  تنبيه الأذان (اشتراك اختياري)
# ────────────────────────────────────────────────────────────────

ADHAN_OFFSETS = [0, 5, 10, 15]
adhan_dirty = True   # يُعاد بناء جدول التنبيهات عند أي تغيير


async def set_adhan(uid: int, offset: int | None):
    global adhan_dirty
    if offset is None:
        await store.pipe([["SREM", K_ADHAN(), uid], ["HSET", K_USER(uid), "adhan", ""]])
    else:
        await store.pipe([["SADD", K_ADHAN(), uid], ["HSET", K_USER(uid), "adhan", offset]])
    adhan_dirty = True


async def adhan_subs() -> set[int]:
    return {int(x) for x in await store.smembers(K_ADHAN())}


# ────────────────────────────────────────────────────────────────
#  وردي من القرآن (مصحف المدينة: 604 صفحات)
# ────────────────────────────────────────────────────────────────

MUSHAF_PAGES = 604


def quran_status(prof: dict) -> dict:
    d = datetime.now(config.TZ).date()
    last = prof.get("qr_last")
    streak = int(prof.get("qr_streak") or 0)
    if last not in (d.isoformat(), (d - timedelta(days=1)).isoformat()):
        streak = 0
    return {"goal": int(prof.get("qr_goal") or 0), "page": int(prof.get("qr_page") or 0),
            "khatma": int(prof.get("qr_khatma") or 0), "total": int(prof.get("qr_total") or 0),
            "today": int(prof.get("qr_today") or 0) if last == d.isoformat() else 0,
            "streak": streak, "best": int(prof.get("qr_best") or 0),
            "done_today": last == d.isoformat()}


async def quran_log(uid: int, pages: int) -> dict:
    """يسجّل قراءة. يعيد الحالة الجديدة + هل اكتملت ختمة."""
    prof = await profile(uid)
    st = quran_status(prof)
    d = datetime.now(config.TZ).date().isoformat()
    page = st["page"] + pages
    khatma = st["khatma"]
    finished = False
    while page >= MUSHAF_PAGES:
        page -= MUSHAF_PAGES
        khatma += 1
        finished = True
    streak = st["streak"] if st["done_today"] else st["streak"] + 1
    today_pages = st["today"] + pages
    await set_profile(uid, qr_page=page, qr_khatma=khatma, qr_total=st["total"] + pages,
                      qr_last=d, qr_today=today_pages, qr_streak=streak,
                      qr_best=max(streak, st["best"]))
    st2 = quran_status(await profile(uid))
    st2["finished"] = finished
    return st2


async def mark_azkar(uid: int, which: str):
    await set_profile(uid, **{f"azkar_{which}": today()})


# ────────────────────────────────────────────────────────────────
#  المراجعة الذكية (نظام لايتنر): الخطأ يعود بعد 1 ثم 3 ثم 7 ثم 16 يوماً
# ────────────────────────────────────────────────────────────────

REVIEW_DAYS = [1, 3, 7, 16]


async def review_wrong(uid, qid):
    import time as _t
    await store.pipe([["ZADD", K_REVIEW(uid), int(_t.time()) + REVIEW_DAYS[0] * 86400, qid],
                      ["HSET", K_RBOX(uid), qid, 0]])


async def review_right(uid, qid) -> str | None:
    """يرقّي السؤال إن كان في المراجعة. يعيد: None (ليس فيها)، "next"، أو "done"."""
    import time as _t
    box = await store.hget(K_RBOX(uid), qid)
    if box is None:
        return None
    box = int(box) + 1
    if box >= len(REVIEW_DAYS):
        await store.pipe([["ZREM", K_REVIEW(uid), qid], ["HDEL", K_RBOX(uid), qid]])
        return "done"
    await store.pipe([["ZADD", K_REVIEW(uid), int(_t.time()) + REVIEW_DAYS[box] * 86400, qid],
                      ["HSET", K_RBOX(uid), qid, box]])
    return "next"


async def review_due(uid, limit=50) -> list[int]:
    import time as _t
    return [int(x) for x in await store.zrangebyscore(K_REVIEW(uid), "-inf", int(_t.time()), 0, limit)]


async def review_counts(uid) -> tuple[int, int]:
    """(المستحق الآن، الكل في المراجعة)."""
    import time as _t
    res = await store.pipe([["ZCOUNT", K_REVIEW(uid), "-inf", int(_t.time())],
                            ["ZCARD", K_REVIEW(uid)]])
    return int(res[0] or 0), int(res[1] or 0)


async def review_forget(uid, qid):
    await store.pipe([["ZREM", K_REVIEW(uid), qid], ["HDEL", K_RBOX(uid), qid]])


async def points_of(uid: int) -> int:
    return int(await store.zscore(K_POINTS(), uid) or 0)


async def rank_of(uid: int):
    r = await store.zrevrank(K_POINTS(), uid)
    return None if r is None else r + 1


async def leaderboard(n=10):
    return await store.zrevrange_withscores(K_POINTS(), 0, n - 1)


def badges_of(prof: dict) -> list[str]:
    try:
        return json.loads(prof.get("badges") or "[]")
    except Exception:
        return []


# ────────────────────────────────────────────────────────────────
#  المفضلة، آخر ما فتح، الإعجابات، التحميلات
# ────────────────────────────────────────────────────────────────

async def toggle_fav(uid, lid) -> bool:
    if await store.sismember(K_FAV(uid), lid):
        await store.srem(K_FAV(uid), lid); return False
    await store.sadd(K_FAV(uid), lid); return True


async def favs(uid) -> set:
    return await store.smembers(K_FAV(uid))


async def push_recent(uid, lid):
    await store.lpush_capped(K_RECENT(uid), lid, 10, dedupe=True)


async def recent(uid) -> list:
    return await store.lrange(K_RECENT(uid), 0, 9)


async def toggle_like(uid, lid) -> tuple[bool, int]:
    if await store.sismember(K_LIKES(lid), uid):
        res = await store.pipe([["SREM", K_LIKES(lid), uid], ["SCARD", K_LIKES(lid)]])
        return False, int(res[1])
    res = await store.pipe([["SADD", K_LIKES(lid), uid], ["SCARD", K_LIKES(lid)]])
    return True, int(res[1])


async def lesson_social(uid, lid) -> dict:
    """حالة الدرس للطالب في نداء واحد: الإعجابات، المفضلة، التحميلات."""
    res = await store.pipe([
        ["SCARD", K_LIKES(lid)], ["SISMEMBER", K_LIKES(lid), uid],
        ["SISMEMBER", K_FAV(uid), lid], ["HGET", K_DL(), lid],
    ])
    return {"likes": int(res[0] or 0), "liked": bool(res[1]),
            "fav": bool(res[2]), "dl": int(res[3] or 0)}


async def count_download(lid):
    await store.hincrby(K_DL(), lid, 1)


async def downloads() -> dict:
    return {k: int(v) for k, v in (await store.hgetall(K_DL())).items()}


# ────────────────────────────────────────────────────────────────
#  الملاحظات
# ────────────────────────────────────────────────────────────────

async def notes(uid) -> list:
    return await store.get_json(K_NOTES(uid), []) or []


async def save_notes(uid, lst):
    await store.set_json(K_NOTES(uid), lst[-100:])


# ────────────────────────────────────────────────────────────────
#  المشرفون
# ────────────────────────────────────────────────────────────────

async def extra_admins() -> set[int]:
    global _admins_cache
    if _admins_cache is None:
        _admins_cache = {int(x) for x in await store.smembers(K_ADMINS())}
    return set(_admins_cache)


async def add_admin(uid: int):
    global _admins_cache
    await store.sadd(K_ADMINS(), uid)
    _admins_cache = None


async def remove_admin(uid: int):
    global _admins_cache, _roles_cache
    await store.pipe([["SREM", K_ADMINS(), uid], ["HDEL", K_ROLES(), uid]])
    _admins_cache = None
    _roles_cache = None


ROLES = {"admin": "🛡️ مشرف عام", "content": "📚 مشرف محتوى"}
_roles_cache: dict | None = None


async def roles() -> dict[int, str]:
    global _roles_cache
    if _roles_cache is None:
        _roles_cache = {int(k): v for k, v in (await store.hgetall(K_ROLES())).items()}
    return dict(_roles_cache)


async def set_role(uid: int, role: str):
    global _roles_cache
    await store.hset(K_ROLES(), {uid: role})
    _roles_cache = None


def reset_caches():
    global _known_users, _admins_cache, _roles_cache
    _known_users = None
    _admins_cache = None
    _roles_cache = None
    _seen_today.clear()

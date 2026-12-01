# ================================================================
#  content.py — الكويز، القاموس، التقويم، الاستطلاع، سجل العمليات
#  مستندات صغيرة تُحفظ كـ JSON وتُخزَّن في الذاكرة.
# ================================================================

import json
import time
import asyncio
import random
from datetime import date, datetime

from .storage import store
from .content_data import DEFAULT_QUIZ
from . import config


class Doc:
    """مستند JSON مخزّن مؤقتاً في الذاكرة مع قفل للكتابة."""

    def __init__(self, name, default_factory):
        self.name = name
        self.default_factory = default_factory
        self._v = None
        self.lock = asyncio.Lock()

    @property
    def key(self):
        return store.k(self.name)

    async def get(self, force=False):
        if self._v is None or force:
            v = await store.get_json(self.key)
            self._v = v if v is not None else self.default_factory()
        return self._v

    async def save(self, v=None):
        if v is not None:
            self._v = v
        await store.set_json(self.key, self._v)

    def reset(self):
        self._v = None


quiz_doc = Doc("quiz", lambda: {"seq": 0, "items": []})
terms_doc = Doc("terms", dict)
cal_doc = Doc("calendar", lambda: {
    "sections": {
        "📌 مواعيد الامتحانات": "لم تُحدَّد المواعيد بعد.",
        "🏖️ العطل الرسمية": "لم تُحدَّد العطل بعد.",
        "⏳ آخر الآجال": "لم تُحدَّد الآجال بعد.",
        "📖 ورد اليوم": "لم يُضبط ورد اليوم بعد.",
        "📜 حديث اليوم": "لم يُضبط حديث اليوم بعد.",
    },
    "exams": [],
})
poll_doc = Doc("poll", lambda: {"active": False})
tt_doc = Doc("timetable", dict)   # {node_id: [حصص]}
faq_doc = Doc("faq", list)        # [{"q", "a"}]
canned_doc = Doc("canned", list)  # [نص]

ALL_DOCS = [quiz_doc, terms_doc, cal_doc, poll_doc, tt_doc, faq_doc, canned_doc]


# ────────────────────────────────────────────────────────────────
#  الكويز
# ────────────────────────────────────────────────────────────────

async def quiz_items() -> list[dict]:
    d = await quiz_doc.get()
    if not d["items"] and not d.get("seeded"):
        async with quiz_doc.lock:
            for q in DEFAULT_QUIZ:
                d["seq"] += 1
                d["items"].append({"id": d["seq"], **q})
            d["seeded"] = True
            await quiz_doc.save()
    return d["items"]


async def quiz_get(qid: int):
    return next((q for q in await quiz_items() if q["id"] == qid), None)


async def quiz_random(exclude=(), subj=None, pool_filter=None):
    items = await quiz_items()
    pool = [q for q in items if (subj is None or q.get("subj") == subj)]
    if pool_filter:
        pool = [q for q in pool if pool_filter(q)]
    fresh = [q for q in pool if q["id"] not in exclude] or pool
    return random.choice(fresh) if fresh else None


async def quiz_count_by_subj() -> dict:
    out = {}
    for q in await quiz_items():
        if q.get("subj"):
            out[q["subj"]] = out.get(q["subj"], 0) + 1
    return out


def parse_bulk_quiz(text: str) -> tuple[list[dict], list[str]]:
    """صيغة الإضافة الجماعية — كل سؤال كتلة تفصلها سطر فارغ:
        نص السؤال
        - خيار خاطئ
        + خيار صحيح
        - خيار خاطئ
        ? شرح اختياري
        * 3        (النقاط، اختياري — الافتراضي 2)
    يعيد (الأسئلة الصحيحة، الأخطاء)."""
    import re as _re
    blocks = _re.split(r"\n\s*\n", text.strip())
    good, errors = [], []
    for n, block in enumerate(blocks, 1):
        lines = [l.strip() for l in block.strip().split("\n") if l.strip()]
        if not lines:
            continue
        q, choices, answer, explain, pts = None, [], None, "", 2
        for l in lines:
            if l[:1] in "+-–✓✔" and len(l) > 1 and q:
                if l[0] in "+✓✔":
                    answer = len(choices)
                choices.append(l[1:].strip()[:60])
            elif l.startswith("?") or l.startswith("؟"):
                explain = l[1:].strip()[:400]
            elif l.startswith("*") and l[1:].strip().isdigit():
                pts = max(1, min(10, int(l[1:].strip())))
            elif q is None:
                q = _re.sub(r"^\d+\s*[\.\-\)]\s*", "", l)[:300]
            else:
                q += " " + l
        if not q:
            errors.append(f"#{n}: لا يوجد نص سؤال")
        elif not 2 <= len(choices) <= 6:
            errors.append(f"#{n} «{q[:30]}»: يلزم 2-6 خيارات تبدأ بـ - أو +")
        elif answer is None:
            errors.append(f"#{n} «{q[:30]}»: لم تحدد الإجابة الصحيحة بـ +")
        else:
            good.append({"q": q, "choices": choices, "answer": answer, "points": pts, "explain": explain})
    return good, errors


async def quiz_add_many(items: list[dict]) -> int:
    d = await quiz_doc.get()
    async with quiz_doc.lock:
        for q in items:
            d["seq"] += 1
            d["items"].append({"id": d["seq"], **q})
        d["seeded"] = True
        await quiz_doc.save()
    return len(items)


async def quiz_add(q: dict) -> int:
    d = await quiz_doc.get()
    async with quiz_doc.lock:
        d["seq"] += 1
        q = {"id": d["seq"], **q}
        d["items"].append(q)
        d["seeded"] = True
        await quiz_doc.save()
    return q["id"]


async def quiz_update(qid: int, **fields):
    d = await quiz_doc.get()
    async with quiz_doc.lock:
        for q in d["items"]:
            if q["id"] == qid:
                q.update(fields)
                if fields.get("subj") is None:
                    q.pop("subj", None)
        await quiz_doc.save()


async def quiz_delete(qid: int):
    d = await quiz_doc.get()
    async with quiz_doc.lock:
        before = len(d["items"])
        d["items"] = [q for q in d["items"] if q["id"] != qid]
        d["seeded"] = True
        await quiz_doc.save()
        return before != len(d["items"])


# ────────────────────────────────────────────────────────────────
#  القاموس
# ────────────────────────────────────────────────────────────────

async def terms() -> dict:
    return await terms_doc.get()


async def term_set(term: str, definition: str):
    t = await terms_doc.get()
    async with terms_doc.lock:
        t[term.strip()] = definition.strip()
        await terms_doc.save()


async def term_delete(term: str) -> bool:
    t = await terms_doc.get()
    async with terms_doc.lock:
        if term in t:
            del t[term]
            await terms_doc.save()
            return True
    return False


# ────────────────────────────────────────────────────────────────
#  التقويم والامتحانات
# ────────────────────────────────────────────────────────────────

async def calendar() -> dict:
    return await cal_doc.get()


async def cal_set_section(name: str, text: str):
    c = await cal_doc.get()
    async with cal_doc.lock:
        c["sections"][name] = text
        await cal_doc.save()


async def cal_delete_section(name: str):
    c = await cal_doc.get()
    async with cal_doc.lock:
        c["sections"].pop(name, None)
        await cal_doc.save()


async def exam_add(title: str, day: str, year_id: str | None = None):
    c = await cal_doc.get()
    async with cal_doc.lock:
        c.setdefault("exams", []).append(
            {"id": int(time.time() * 1000) % 10**9, "title": title, "date": day, "year": year_id})
        c["exams"].sort(key=lambda e: e["date"])
        await cal_doc.save()


async def exam_delete(eid: int):
    c = await cal_doc.get()
    async with cal_doc.lock:
        c["exams"] = [e for e in c.get("exams", []) if e["id"] != eid]
        await cal_doc.save()


def days_until(day_str: str) -> int | None:
    try:
        d = date.fromisoformat(day_str)
    except Exception:
        return None
    return (d - datetime.now(config.TZ).date()).days


async def upcoming_exams(year_id: str | None = None, include_past=False) -> list[dict]:
    c = await cal_doc.get()
    out = []
    for e in c.get("exams", []):
        n = days_until(e["date"])
        if n is None or (n < 0 and not include_past):
            continue
        if year_id and e.get("year") and e["year"] != year_id:
            continue
        out.append({**e, "days": n})
    return out


def parse_date(s: str) -> str | None:
    """يقبل 2027-01-15 أو 15/01/2027 أو 15-1-2027."""
    s = s.strip().replace(" ", "")
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return None


# ────────────────────────────────────────────────────────────────
#  جدول المحاضرات
# ────────────────────────────────────────────────────────────────

DAYS = ["الأحد", "الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت"]


def today_index() -> int:
    """0 = الأحد ... 6 = السبت."""
    return (datetime.now(config.TZ).weekday() + 1) % 7


def _day_index(word: str):
    from .ui import normalize_ar
    w = normalize_ar(word)
    for i, d in enumerate(DAYS):
        nd = normalize_ar(d)
        if w == nd or w == nd.replace("ال", "", 1):
            return i
    return None


def _parse_time(s: str):
    import re as _re
    m = _re.fullmatch(r"(\d{1,2})[:h\.]?(\d{2})?", s.strip())
    if not m:
        return None
    h, mm = int(m.group(1)), int(m.group(2) or 0)
    if not (0 <= h < 24 and 0 <= mm < 60):
        return None
    return f"{h:02d}:{mm:02d}"


def parse_timetable(text: str) -> tuple[list[dict], list[str]]:
    """كل سطر:  اليوم | 08:00-09:30 | المادة | القاعة | الأستاذ  (الأخيران اختياريان)."""
    good, bad = [], []
    for line in text.split("\n"):
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 3:
            bad.append(line); continue
        day = _day_index(parts[0])
        times = parts[1].replace("–", "-").replace("—", "-").split("-")
        start = _parse_time(times[0]) if times else None
        end = _parse_time(times[1]) if len(times) > 1 else None
        if day is None or not start or not parts[2]:
            bad.append(line); continue
        good.append({"day": day, "start": start, "end": end or "", "subj": parts[2][:50],
                     "room": parts[3][:30] if len(parts) > 3 else "",
                     "prof": parts[4][:40] if len(parts) > 4 else ""})
    good.sort(key=lambda e: (e["day"], e["start"]))
    return good, bad


async def timetable_all() -> dict:
    return await tt_doc.get()


async def timetable_for(node_ids) -> tuple[str | None, list[dict]]:
    """أول عقدة (تخصص ثم سنة) لها جدول."""
    tt = await tt_doc.get()
    for nid in node_ids:
        if nid and tt.get(nid):
            return nid, tt[nid]
    return None, []


async def timetable_set(nid: str, entries: list[dict]):
    tt = await tt_doc.get()
    async with tt_doc.lock:
        if entries:
            tt[nid] = entries
        else:
            tt.pop(nid, None)
        await tt_doc.save()


# ────────────────────────────────────────────────────────────────
#  الاستطلاع (الأصوات في Hash منفصل لتفادي التعارض)
# ────────────────────────────────────────────────────────────────

def K_VOTES(): return store.k("poll", "votes")


async def poll_create(question, options):
    await poll_doc.save({"active": True, "id": int(time.time()), "question": question,
                         "options": options})
    await store.delete(K_VOTES())


async def poll_vote(uid, choice):
    await store.hset(K_VOTES(), {uid: choice})


async def poll_counts() -> tuple[list[int], int]:
    p = await poll_doc.get()
    votes = await store.hgetall(K_VOTES())
    counts = [0] * len(p.get("options", []))
    for v in votes.values():
        i = int(v)
        if 0 <= i < len(counts):
            counts[i] += 1
    return counts, len(votes)


async def poll_close():
    p = await poll_doc.get()
    p["active"] = False
    await poll_doc.save()


# ────────────────────────────────────────────────────────────────
#  سجل عمليات المشرفين
# ────────────────────────────────────────────────────────────────

def K_AUDIT(): return store.k("audit")


async def audit(uid: int, name: str, action: str):
    entry = json.dumps({"t": int(time.time()), "uid": uid, "name": name, "a": action},
                       ensure_ascii=False)
    try:
        await store.lpush_capped(K_AUDIT(), entry, 200)
    except Exception:
        pass


async def audit_list(n=20) -> list[dict]:
    return [json.loads(x) for x in await store.lrange(K_AUDIT(), 0, n - 1)]


# ────────────────────────────────────────────────────────────────
#  ربط رسائل الطلاب بالمجموعة (تنتهي بعد 60 يوماً)
# ────────────────────────────────────────────────────────────────

def K_MSG(mid): return store.k("msg", mid)


async def map_message(admin_msg_id: int, student_id: int, header_id: int | None = None):
    val = json.dumps({"s": student_id, "h": header_id})
    await store.set(K_MSG(admin_msg_id), val, ex=60 * 86400)


async def lookup_message(admin_msg_id: int):
    v = await store.get(K_MSG(admin_msg_id))
    if not v:
        return None
    try:
        return json.loads(v)
    except Exception:
        try:
            return {"s": int(v), "h": None}
        except Exception:
            return None


# ────────────────────────────────────────────────────────────────
#  الأسئلة الشائعة
# ────────────────────────────────────────────────────────────────

_STOP = {"ما", "ماذا", "هل", "كيف", "متى", "اين", "من", "في", "على", "الى", "عن", "لي", "او",
         "ان", "هو", "هي", "هذا", "هذه", "التي", "الذي", "كم", "لماذا", "مع", "يا", "اريد", "ممكن"}


def _words(s: str) -> set:
    from .ui import normalize_ar
    stop = {normalize_ar(w) for w in _STOP}
    out = set()
    for w in normalize_ar(s).split():
        if w in stop:
            continue
        if w.startswith("ال") and len(w) > 4:
            w = w[2:]
        for suf in ("ات", "ون", "ين"):
            if w.endswith(suf) and len(w) > 5:
                w = w[:-2]
                break
        if len(w) >= 3:
            out.add(w)
    return out


async def faq() -> list[dict]:
    return await faq_doc.get()


async def faq_add_many(pairs: list[tuple[str, str]]):
    f = await faq_doc.get()
    async with faq_doc.lock:
        f.extend({"q": q, "a": a} for q, a in pairs)
        await faq_doc.save()


async def faq_delete(i: int):
    f = await faq_doc.get()
    async with faq_doc.lock:
        if 0 <= i < len(f):
            f.pop(i)
            await faq_doc.save()


async def faq_match(text: str, limit=3) -> list[int]:
    """أقرب الأسئلة الشائعة لنص الطالب (تطابق الكلمات بعد التطبيع)."""
    tw = _words(text)
    if not tw:
        return []
    scored = []
    for i, item in enumerate(await faq_doc.get()):
        qw = _words(item["q"])
        if not qw:
            continue
        common = len(tw & qw)
        score = common / len(qw)
        if common >= 2 or (common == 1 and len(qw) <= 2):
            if score >= 0.4:
                scored.append((score, common, i))
    scored.sort(reverse=True)
    return [i for _, _, i in scored[:limit]]


# ────────────────────────────────────────────────────────────────
#  الردود الجاهزة وحالة رسائل الطلاب (التذاكر)
# ────────────────────────────────────────────────────────────────

async def canned() -> list[str]:
    return await canned_doc.get()


async def canned_add(texts: list[str]):
    c = await canned_doc.get()
    async with canned_doc.lock:
        c.extend(texts)
        await canned_doc.save()


async def canned_delete(i: int):
    c = await canned_doc.get()
    async with canned_doc.lock:
        if 0 <= i < len(c):
            c.pop(i)
            await canned_doc.save()


def K_TICKETS(): return store.k("tickets")
def K_TICKET(h): return store.k("ticket", h)


async def ticket_open(header_id: int, student_id: int, header_html: str, preview: str):
    import time as _t
    await store.pipe([
        ["ZADD", K_TICKETS(), int(_t.time()), header_id],
        ["SET", K_TICKET(header_id), json.dumps({"s": student_id, "html": header_html, "p": preview[:80]},
                                                ensure_ascii=False), "EX", 60 * 86400],
    ])


async def ticket_get(header_id: int):
    return await store.get_json(K_TICKET(header_id))


async def ticket_close(header_id: int) -> dict | None:
    """يعيد بيانات التذكرة إن كانت مفتوحة وأُغلقت الآن."""
    removed = await store.raw("ZREM", K_TICKETS(), header_id)
    if not removed:
        return None
    return await ticket_get(header_id)


async def tickets_open(limit=30) -> list[tuple[int, int]]:
    res = await store.raw("ZRANGE", K_TICKETS(), 0, limit - 1, "WITHSCORES") or []
    from .storage import pairs_of
    return [(int(m), int(float(s))) for m, s in pairs_of(res)]


# ────────────────────────────────────────────────────────────────
#  الإعلانات المجدولة
# ────────────────────────────────────────────────────────────────

def K_SCHED(): return store.k("sched")


_sched_next = {"ts": None, "checked": 0.0}


async def sched_next_due() -> int | None:
    """موعد أقرب إعلان مجدول، من الذاكرة (يُحدَّث عند أي تغيير، أو كل 30 دقيقة)
    — حتى لا نسأل Upstash كل دقيقة بلا داعٍ."""
    import time as _t
    if _sched_next["checked"] and _t.time() - _sched_next["checked"] < 1800:
        return _sched_next["ts"]
    from .storage import pairs_of
    res = await store.raw("ZRANGE", K_SCHED(), 0, 0, "WITHSCORES") or []
    p = pairs_of(res)
    _sched_next.update(ts=int(float(p[0][1])) if p else None, checked=_t.time())
    return _sched_next["ts"]


def _sched_invalidate():
    _sched_next.update(ts=None, checked=0.0)


async def sched_add(ts: int, item: dict):
    await store.raw("ZADD", K_SCHED(), ts, json.dumps(item, ensure_ascii=False))
    _sched_invalidate()


async def sched_list() -> list[tuple[int, dict, str]]:
    res = await store.raw("ZRANGE", K_SCHED(), 0, 49, "WITHSCORES") or []
    from .storage import pairs_of
    return [(int(float(s)), json.loads(m), m) for m, s in pairs_of(res)]


async def sched_pop_due(now: int) -> list[dict]:
    """يسحب الإعلانات المستحقة (ZREM ذرّي: لا تُرسل مرتين حتى مع نسختين)."""
    nxt = await sched_next_due()
    if nxt is None or nxt > now:
        return []
    out = []
    for raw in await store.raw("ZRANGEBYSCORE", K_SCHED(), "-inf", now, "LIMIT", 0, 20) or []:
        if await store.raw("ZREM", K_SCHED(), raw):
            out.append(json.loads(raw))
    _sched_invalidate()
    return out


async def sched_cancel(raw: str) -> bool:
    _sched_invalidate()
    return bool(await store.raw("ZREM", K_SCHED(), raw))


def parse_when(s: str):
    """يقبل: 18:30 (اليوم أو غداً إن مضى) · غدا 18:30 · 2026-12-05 18:30 · 05/12 18:30 · 05/12/2026 18:30"""
    import re as _re
    from datetime import timedelta
    s = " ".join(s.strip().split())
    now = datetime.now(config.TZ)
    m = _re.fullmatch(r"(?:(غدا|غداً|بكرة)\s+)?(\d{1,2})[:h\.](\d{2})", s)
    if m:
        h, mi = int(m.group(2)), int(m.group(3))
        if h > 23 or mi > 59:
            return None
        t = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if m.group(1):
            t += timedelta(days=1)
        elif t <= now:
            t += timedelta(days=1)
        return t
    m = _re.fullmatch(r"(\S+)\s+(\d{1,2})[:h\.](\d{2})", s)
    if not m:
        return None
    d = None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m", "%d-%m"):
        try:
            d = datetime.strptime(m.group(1), fmt)
            if "%Y" not in fmt:
                d = d.replace(year=now.year)
            break
        except ValueError:
            pass
    if not d or int(m.group(2)) > 23 or int(m.group(3)) > 59:
        return None
    t = d.replace(hour=int(m.group(2)), minute=int(m.group(3)), tzinfo=config.TZ)
    return t


def reset_caches():
    for d in ALL_DOCS:
        d.reset()
    _sched_invalidate()

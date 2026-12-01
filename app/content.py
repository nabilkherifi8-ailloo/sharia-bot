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

ALL_DOCS = [quiz_doc, terms_doc, cal_doc, poll_doc]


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


async def quiz_random(exclude=(), subj=None):
    items = await quiz_items()
    pool = [q for q in items if (subj is None or q.get("subj") == subj)]
    fresh = [q for q in pool if q["id"] not in exclude] or pool
    return random.choice(fresh) if fresh else None


async def quiz_add(q: dict) -> int:
    d = await quiz_doc.get()
    async with quiz_doc.lock:
        d["seq"] += 1
        q = {"id": d["seq"], **q}
        d["items"].append(q)
        d["seeded"] = True
        await quiz_doc.save()
    return q["id"]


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


def reset_caches():
    for d in ALL_DOCS:
        d.reset()

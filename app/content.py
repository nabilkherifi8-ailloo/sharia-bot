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

ALL_DOCS = [quiz_doc, terms_doc, cal_doc, poll_doc, tt_doc]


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


def reset_caches():
    for d in ALL_DOCS:
        d.reset()

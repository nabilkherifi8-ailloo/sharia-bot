# ================================================================
#  catalog.py — شجرة الدروس بمعرّفات ثابتة
#  ─────────────────────────────────────────────────────────────
#  السنة ← التخصص ← السداسي ← المادة ← الدروس
#  لكل عقدة ولكل درس معرّف ثابت قصير، فلا تختلط الإعجابات والتحميلات
#  والمفضلة عند الحذف أو إعادة الترتيب، وتصبح الأزرار بلا حالة
#  (تعمل حتى بعد إعادة تشغيل البوت).
#  الشجرة محفوظة في مفتاح واحد ومخزّنة في الذاكرة لسرعة التصفح.
# ================================================================

import time
import asyncio
import json

from .storage import store
from .ui import normalize_ar
from . import config

KINDS = ["year", "spec", "sem", "subj"]
KIND_LABEL = {"year": "السنة", "spec": "التخصص", "sem": "السداسي", "subj": "المادة"}

CATS = {"dars": "📖 درس", "mulakhkhas": "📋 ملخص", "imtihan": "📝 امتحان"}
CAT_ICON = {"dars": "📖", "mulakhkhas": "📋", "imtihan": "📝"}

KEY = None  # يُضبط عند أول استعمال
TRASH_KEY = None

_doc: dict | None = None
_lock = asyncio.Lock()


def _keys():
    global KEY, TRASH_KEY
    KEY = store.k("catalog")
    TRASH_KEY = store.k("trash")


def empty_doc():
    return {"v": 1, "seq": 0, "roots": [], "nodes": {}, "lessons": {}}


def cat_from_label(label: str) -> str:
    label = label or ""
    for code, lbl in CATS.items():
        if label == code or label in lbl or lbl.split()[-1] in label:
            return code
    return "dars"


# ────────────────────────────────────────────────────────────────
#  التحميل والحفظ
# ────────────────────────────────────────────────────────────────

async def load(force=False) -> dict:
    global _doc
    if KEY is None:
        _keys()
    if _doc is None or force:
        d = await store.get_json(KEY)
        _doc = d if isinstance(d, dict) and "nodes" in d else empty_doc()
    return _doc


async def save():
    await store.set_json(KEY, _doc)


def doc() -> dict:
    if _doc is None:
        raise RuntimeError("catalog not loaded")
    return _doc


def set_doc(d: dict):
    global _doc
    if KEY is None:
        _keys()
    _doc = d


def _new_id(prefix: str) -> str:
    d = doc()
    d["seq"] += 1
    return f"{prefix}{_b36(d['seq'])}"


def _b36(n: int) -> str:
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    s = ""
    while True:
        n, r = divmod(n, 36)
        s = chars[r] + s
        if n == 0:
            return s


# ────────────────────────────────────────────────────────────────
#  القراءة
# ────────────────────────────────────────────────────────────────

def node(nid):
    return doc()["nodes"].get(nid)


def lesson(lid):
    return doc()["lessons"].get(lid)


def children(nid=None) -> list[dict]:
    d = doc()
    ids = d["roots"] if nid in (None, "", "root") else (node(nid) or {}).get("children", [])
    return [d["nodes"][c] for c in ids if c in d["nodes"]]


def kind_at_depth(depth: int) -> str:
    return KINDS[min(depth, len(KINDS) - 1)]


def depth(nid) -> int:
    n, dep = node(nid), 0
    while n and n.get("parent"):
        dep += 1
        n = node(n["parent"])
    return dep


def path_nodes(nid) -> list[dict]:
    out, n = [], node(nid)
    while n:
        out.append(n)
        n = node(n.get("parent")) if n.get("parent") else None
    return list(reversed(out))


def path_text(nid, sep=" ← ") -> str:
    return sep.join(n["name"] for n in path_nodes(nid))


def lessons_of(subj_id) -> list[dict]:
    d = doc()
    n = node(subj_id) or {}
    return [d["lessons"][i] for i in n.get("items", []) if i in d["lessons"]]


def count_lessons(nid=None) -> int:
    if nid in (None, "", "root"):
        return len(doc()["lessons"])
    n = node(nid)
    if not n:
        return 0
    if n["kind"] == "subj":
        return len(n.get("items", []))
    return sum(count_lessons(c) for c in n.get("children", []))


def ancestor_of_kind(nid, kind):
    for n in path_nodes(nid):
        if n["kind"] == kind:
            return n
    return None


def is_new(les: dict) -> bool:
    added = les.get("added") or 0
    return added and (time.time() - added) < config.NEW_DAYS * 86400


def all_lessons():
    return list(doc()["lessons"].values())


def recent_lessons(limit=20, under=None) -> list[dict]:
    items = [l for l in all_lessons() if l.get("added")]
    if under:
        items = [l for l in items if under in [n["id"] for n in path_nodes(l["subj"])]]
    items.sort(key=lambda l: l["added"], reverse=True)
    return items[:limit]


def search(query: str, limit=25) -> list[dict]:
    """بحث في عنوان الدرس واسم المادة ومساره، مع تطبيع العربية."""
    words = normalize_ar(query).split()
    if not words:
        return []
    scored = []
    for les in all_lessons():
        title = normalize_ar(les["title"])
        path = normalize_ar(path_text(les["subj"], " "))
        hay = f"{title} {path}"
        if all(w in hay for w in words):
            score = sum(2 if w in title else 1 for w in words)
            scored.append((score, les.get("added") or 0, les))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [x[2] for x in scored[:limit]]


def search_nodes(query: str, limit=10) -> list[dict]:
    words = normalize_ar(query).split()
    if not words:
        return []
    out = [n for n in doc()["nodes"].values()
           if n["kind"] == "subj" and all(w in normalize_ar(n["name"]) for w in words)]
    return out[:limit]


# ────────────────────────────────────────────────────────────────
#  الكتابة (كلها تحت قفل ثم حفظ)
# ────────────────────────────────────────────────────────────────

async def add_node(parent, name: str) -> str:
    async with _lock:
        d = doc()
        name = name.strip()
        siblings = children(parent)
        for s in siblings:
            if normalize_ar(s["name"]) == normalize_ar(name):
                return s["id"]
        kind = "year" if parent in (None, "", "root") else KINDS[min(depth(parent) + 1, 3)]
        nid = _new_id("n")
        n = {"id": nid, "name": name, "kind": kind,
             "parent": None if parent in (None, "", "root") else parent, "children": []}
        if kind == "subj":
            n["items"] = []
            n.pop("children")
        d["nodes"][nid] = n
        if n["parent"]:
            d["nodes"][parent].setdefault("children", []).append(nid)
        else:
            d["roots"].append(nid)
        await save()
        return nid


async def rename_node(nid, name: str):
    async with _lock:
        node(nid)["name"] = name.strip()
        await save()


async def move_node(nid, delta: int):
    """تحريك العقدة لأعلى (-1) أو لأسفل (+1) بين أخواتها."""
    async with _lock:
        n = node(nid)
        lst = node(n["parent"])["children"] if n.get("parent") else doc()["roots"]
        i = lst.index(nid)
        j = i + delta
        if 0 <= j < len(lst):
            lst[i], lst[j] = lst[j], lst[i]
            await save()


def _collect(nid, nodes, lessons):
    n = node(nid)
    nodes[nid] = n
    for c in n.get("children", []):
        _collect(c, nodes, lessons)
    for lid in n.get("items", []):
        if lid in doc()["lessons"]:
            lessons[lid] = doc()["lessons"][lid]


async def delete_node(nid, by=None) -> int:
    """حذف عقدة كاملة ونقلها إلى سلة المحذوفات. يعيد عدد الدروس."""
    async with _lock:
        d = doc()
        n = node(nid)
        if not n:
            return 0
        nodes, lessons = {}, {}
        _collect(nid, nodes, lessons)
        entry = {"type": "node", "at": time.time(), "by": by,
                 "label": path_text(nid), "parent": n.get("parent"),
                 "nodes": nodes, "lessons": lessons}
        if n.get("parent") and node(n["parent"]):
            node(n["parent"])["children"].remove(nid)
        elif nid in d["roots"]:
            d["roots"].remove(nid)
        for k in nodes:
            d["nodes"].pop(k, None)
        for k in lessons:
            d["lessons"].pop(k, None)
        await save()
        await _trash_push(entry)
        return len(lessons)


async def add_lesson(subj_id, title, *, file_id=None, url=None, cat="dars", by=None,
                     added=None) -> str:
    async with _lock:
        d = doc()
        lid = _new_id("l")
        les = {"id": lid, "title": title.strip()[:200], "cat": cat, "subj": subj_id,
               "added": time.time() if added is None else added, "by": by}
        if url:
            les["url"] = url
        else:
            les["file"] = file_id
        d["lessons"][lid] = les
        d["nodes"][subj_id].setdefault("items", []).append(lid)
        await save()
        return lid


async def update_lesson(lid, **fields):
    async with _lock:
        lesson(lid).update(fields)
        await save()


async def move_lesson(lid, new_subj):
    async with _lock:
        les = lesson(lid)
        old = node(les["subj"])
        if old and lid in old.get("items", []):
            old["items"].remove(lid)
        node(new_subj).setdefault("items", []).append(lid)
        les["subj"] = new_subj
        await save()


async def shift_lesson(lid, delta: int):
    async with _lock:
        items = node(lesson(lid)["subj"])["items"]
        i = items.index(lid)
        j = i + delta
        if 0 <= j < len(items):
            items[i], items[j] = items[j], items[i]
            await save()


async def delete_lesson(lid, by=None):
    async with _lock:
        d = doc()
        les = d["lessons"].pop(lid, None)
        if not les:
            return None
        n = node(les["subj"])
        if n and lid in n.get("items", []):
            n["items"].remove(lid)
        await save()
    await _trash_push({"type": "lesson", "at": time.time(), "by": by,
                       "label": f"{les['title']} ({path_text(les['subj'])})",
                       "lesson": les})
    return les


# ────────────────────────────────────────────────────────────────
#  سلة المحذوفات
# ────────────────────────────────────────────────────────────────

async def _trash_push(entry):
    await store.lpush_capped(TRASH_KEY, json.dumps(entry, ensure_ascii=False), 50)


async def trash_list() -> list[dict]:
    if TRASH_KEY is None:
        _keys()
    out = []
    for raw in await store.lrange(TRASH_KEY, 0, 49):
        try:
            out.append(json.loads(raw))
        except Exception:
            pass
    return out


async def trash_restore(index: int) -> str:
    """استرجاع عنصر من السلة. يعيد رسالة توضح النتيجة."""
    entries = await store.lrange(TRASH_KEY, 0, 49)
    if not (0 <= index < len(entries)):
        return "⚠️ العنصر غير موجود."
    raw = entries[index]
    e = json.loads(raw)
    async with _lock:
        d = doc()
        if e["type"] == "lesson":
            les = e["lesson"]
            if les["subj"] not in d["nodes"]:
                return "⚠️ المادة الأصلية لم تعد موجودة — استرجع المادة أولاً."
            d["lessons"][les["id"]] = les
            d["nodes"][les["subj"]].setdefault("items", []).append(les["id"])
        else:
            parent = e.get("parent")
            if parent and parent not in d["nodes"]:
                return "⚠️ المسار الأب لم يعد موجوداً — استرجعه أولاً."
            d["nodes"].update(e["nodes"])
            d["lessons"].update(e["lessons"])
            root_id = next(k for k, v in e["nodes"].items()
                           if v.get("parent") == parent)
            if parent:
                d["nodes"][parent].setdefault("children", []).append(root_id)
            else:
                d["roots"].append(root_id)
        await save()
    await store.raw("LREM", TRASH_KEY, 1, raw)
    return f"✅ استُرجع: {e['label']}"

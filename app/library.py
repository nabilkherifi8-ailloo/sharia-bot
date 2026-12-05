# ================================================================
#  library.py — المكتبة المصغّرة: أقسام ← كتب (ملفات في تيليغرام)
#  ─────────────────────────────────────────────────────────────
#  الكتب نفسها محفوظة على خوادم تيليغرام (معرّف الملف فقط هنا)،
#  والفهرس كله في مفتاح واحد ومخزّن في الذاكرة لسرعة التصفح.
#  معرّفات الكتب تبدأ بـ b والأقسام بـ c، وهي ثابتة لا تتغيّر.
# ================================================================

import time
import asyncio

from .storage import store
from .ui import normalize_ar

DEFAULT_CATS = [
    "🕋 العقيدة",
    "📖 التفسير وعلوم القرآن",
    "📜 الحديث وعلومه",
    "⚖️ الفقه المالكي",
    "🧭 أصول الفقه والقواعد",
    "✍️ اللغة العربية",
    "🕰️ السيرة والتاريخ",
    "🧾 المتون",
]

LEVELS = {"": "—", "1": "🌱 مبتدئ", "2": "🌿 متوسط", "3": "🌳 متقدم"}
LEVEL_ORDER = ["", "1", "2", "3"]
LEVEL_ICON = {"": "📕", "1": "🌱", "2": "🌿", "3": "🌳"}

_doc: dict | None = None
_lock = asyncio.Lock()


def K_DOC(): return store.k("library")
def K_DL(): return store.k("library", "dl")


def _empty():
    d = {"v": 1, "seq": 0, "cats": [], "cnodes": {}, "books": {}}
    for name in DEFAULT_CATS:
        d["seq"] += 1
        cid = f"c{_b36(d['seq'])}"
        d["cats"].append(cid)
        d["cnodes"][cid] = {"id": cid, "name": name, "items": []}
    return d


def _b36(n: int) -> str:
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    s = ""
    while True:
        n, r = divmod(n, 36)
        s = chars[r] + s
        if n == 0:
            return s


async def load(force=False) -> dict:
    global _doc
    if _doc is None or force:
        d = await store.get_json(K_DOC())
        if isinstance(d, dict) and "books" in d:
            _doc = d
        else:
            _doc = _empty()
            await store.set_json(K_DOC(), _doc)
    return _doc


def reset_cache():
    global _doc
    _doc = None


async def _save():
    await store.set_json(K_DOC(), _doc)


def _new_id(prefix):
    _doc["seq"] += 1
    return f"{prefix}{_b36(_doc['seq'])}"


# ────────────────────────────────────────────────────────────────
#  القراءة (بعد load)
# ────────────────────────────────────────────────────────────────

def cats() -> list[dict]:
    return [_doc["cnodes"][c] for c in _doc["cats"] if c in _doc["cnodes"]]


def cat(cid):
    return _doc["cnodes"].get(cid)


def book(bid):
    return (_doc or {}).get("books", {}).get(bid)


def books_of(cid) -> list[dict]:
    c = cat(cid) or {}
    return [_doc["books"][b] for b in c.get("items", []) if b in _doc["books"]]


def books_at(cid, level) -> list[dict]:
    """كتب القسم في مستوى: 1/2/3، أو n لغير المصنّفة، أو a للكل."""
    books = books_of(cid)
    if level == "a":
        return books
    lv = "" if level == "n" else level
    return [b for b in books if (b.get("level") or "") == lv]


def count(cid=None) -> int:
    return len(_doc["books"]) if cid is None else len((cat(cid) or {}).get("items", []))


def recent(limit=15) -> list[dict]:
    items = sorted(_doc["books"].values(), key=lambda b: b.get("added") or 0, reverse=True)
    return items[:limit]


def for_year(year_id) -> list[dict]:
    if not year_id:
        return []
    return [b for b in _doc["books"].values() if year_id in (b.get("years") or [])]


def search(query: str, limit=25) -> list[dict]:
    words = normalize_ar(query).split()
    if not words:
        return []
    scored = []
    for b in _doc["books"].values():
        title, author = normalize_ar(b["title"]), normalize_ar(b.get("author", ""))
        hay = f"{title} {author}"
        if all(w in hay for w in words):
            score = sum(2 if w in title else 1 for w in words)
            scored.append((score, b.get("added") or 0, b))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [x[2] for x in scored[:limit]]


def label(b, with_author=True) -> str:
    s = f"📕 {b['title']}"
    if with_author and b.get("author"):
        s += f" — {b['author']}"
    return s


def _count(n: int, one: str, two: str, few: str, many: str, bold=False) -> str:
    """العدد مع المعدود حسب قواعد العربية: كتاب واحد، كتابان، 3 كتب، 11 كتاباً، 100 كتاب."""
    n = int(n or 0)
    if n == 1:
        return f"{one} واحد"
    if n == 2:
        return two
    num = f"<b>{n}</b>" if bold else str(n)
    r = n % 100
    if 3 <= r <= 10:
        return f"{num} {few}"
    if n == 0 or r in (0, 1, 2):
        return f"{num} {one}"
    return f"{num} {many}"


def n_books(n, bold=False) -> str:
    return _count(n, "كتاب", "كتابان", "كتب", "كتاباً", bold)


def n_downloads(n, bold=False) -> str:
    return _count(n, "تحميل", "تحميلان", "تحميلات", "تحميلاً", bold)


def human_size(n) -> str:
    if not n:
        return "—"
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.1f} MB"
    return f"{max(1, n // 1024)} KB"


async def downloads(bid) -> int:
    v = await store.hget(K_DL(), bid)
    return int(v or 0)


async def count_download(bid):
    await store.hincrby(K_DL(), bid, 1)


async def total_downloads() -> int:
    return sum(int(v or 0) for v in (await store.hgetall(K_DL()) or {}).values())


# ────────────────────────────────────────────────────────────────
#  الكتابة
# ────────────────────────────────────────────────────────────────

def parse_caption(text: str) -> tuple[str, str]:
    """«العنوان — المؤلف» أو «العنوان | المؤلف» أو سطران: العنوان ثم المؤلف."""
    text = (text or "").strip()
    if not text:
        return "", ""
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    if len(lines) >= 2:
        author = lines[1]
        for p in ("المؤلف:", "المؤلف :", "تأليف:", "تأليف"):
            if author.startswith(p):
                author = author[len(p):].strip()
        return lines[0][:200], author[:120]
    line = lines[0]
    for sep in (" — ", " – ", " | ", "|", " - "):
        if sep in line:
            t, a = line.split(sep, 1)
            return t.strip()[:200], a.strip()[:120]
    return line[:200], ""


async def add_cat(name: str) -> str:
    async with _lock:
        name = name.strip()[:60]
        for c in cats():
            if normalize_ar(c["name"]) == normalize_ar(name):
                return c["id"]
        cid = _new_id("c")
        _doc["cnodes"][cid] = {"id": cid, "name": name, "items": []}
        _doc["cats"].append(cid)
        await _save()
        return cid


async def rename_cat(cid, name: str):
    async with _lock:
        cat(cid)["name"] = name.strip()[:60]
        await _save()


async def move_cat(cid, delta: int):
    async with _lock:
        lst = _doc["cats"]
        i = lst.index(cid)
        j = i + delta
        if 0 <= j < len(lst):
            lst[i], lst[j] = lst[j], lst[i]
            await _save()


async def delete_cat(cid) -> bool:
    """يحذف القسم إن كان فارغاً فقط."""
    async with _lock:
        c = cat(cid)
        if not c or c.get("items"):
            return False
        _doc["cnodes"].pop(cid)
        _doc["cats"].remove(cid)
        await _save()
        return True


async def add_book(cid, title, *, file_id, author="", size=0, by=None, fname="", level="") -> str:
    async with _lock:
        bid = _new_id("b")
        _doc["books"][bid] = {"id": bid, "title": (title or "كتاب").strip()[:200], "author": author.strip()[:120],
                              "cat": cid, "level": level, "file": file_id, "size": int(size or 0),
                              "fname": fname[:120], "years": [], "added": time.time(), "by": by}
        _doc["cnodes"][cid]["items"].append(bid)
        await _save()
        return bid


async def update_book(bid, **fields):
    async with _lock:
        book(bid).update(fields)
        await _save()


async def move_book(bid, new_cid):
    async with _lock:
        b = book(bid)
        old = cat(b["cat"])
        if old and bid in old["items"]:
            old["items"].remove(bid)
        cat(new_cid)["items"].append(bid)
        b["cat"] = new_cid
        await _save()


async def toggle_year(bid, year_id) -> bool:
    async with _lock:
        b = book(bid)
        ys = b.setdefault("years", [])
        if year_id in ys:
            ys.remove(year_id)
            on = False
        else:
            ys.append(year_id)
            on = True
        await _save()
        return on


async def delete_book(bid):
    async with _lock:
        b = _doc["books"].pop(bid, None)
        if not b:
            return None
        c = cat(b["cat"])
        if c and bid in c["items"]:
            c["items"].remove(bid)
        await _save()
    await store.hdel(K_DL(), bid)
    return b

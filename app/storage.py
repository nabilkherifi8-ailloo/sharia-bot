# ================================================================
#  storage.py — طبقة التخزين (Upstash Redis عبر REST، غير متزامنة)
#  ─────────────────────────────────────────────────────────────
#  • كل الأوامر async فلا يتجمّد البوت أثناء القراءة والكتابة.
#  • نستعمل بُنى Redis الصحيحة (Set/Hash/ZSet/List) بدل JSON واحد
#    ضخم، فلا تضيع البيانات عند ضغط طالبين في نفس اللحظة.
#  • إن لم تُضبط متغيرات Upstash يعمل البوت بذاكرة محلية مؤقتة
#    (مفيد للتجربة فقط — البيانات تُمحى عند إعادة التشغيل).
# ================================================================

import json
import time
import fnmatch
import logging

import httpx

from . import config

log = logging.getLogger(__name__)


class StorageError(Exception):
    pass


# ────────────────────────────────────────────────────────────────
#  الواجهة الخلفية: Upstash REST
# ────────────────────────────────────────────────────────────────

class UpstashBackend:
    name = "Upstash"

    def __init__(self, url: str, token: str):
        self.url = url
        self.client = httpx.AsyncClient(
            timeout=15,
            headers={"Authorization": f"Bearer {token}"},
        )

    async def execute(self, *args):
        try:
            r = await self.client.post(self.url, json=[str(a) for a in args])
            j = r.json()
        except Exception as e:
            raise StorageError(f"Upstash {args[0]}: {e}") from e
        if r.status_code != 200 or "error" in j:
            raise StorageError(f"Upstash {args[0]} [{r.status_code}]: {j.get('error', j)}")
        return j.get("result")

    async def pipeline(self, commands):
        if not commands:
            return []
        try:
            r = await self.client.post(
                f"{self.url}/pipeline",
                json=[[str(a) for a in c] for c in commands],
            )
            j = r.json()
        except Exception as e:
            raise StorageError(f"Upstash pipeline: {e}") from e
        if r.status_code != 200 or not isinstance(j, list):
            raise StorageError(f"Upstash pipeline [{r.status_code}]: {j}")
        out = []
        for item in j:
            if "error" in item:
                raise StorageError(f"Upstash pipeline item: {item['error']}")
            out.append(item.get("result"))
        return out

    async def close(self):
        await self.client.aclose()


# ────────────────────────────────────────────────────────────────
#  الواجهة الخلفية: ذاكرة محلية (للتجربة والاختبارات)
#  تحاكي فقط أوامر Redis التي يستعملها البوت.
# ────────────────────────────────────────────────────────────────

class MemoryBackend:
    name = "Memory"

    def __init__(self):
        self.data = {}
        self.expiry = {}

    def _alive(self, k):
        exp = self.expiry.get(k)
        if exp is not None and exp <= time.time():
            self.data.pop(k, None)
            self.expiry.pop(k, None)
        return k in self.data

    def _get(self, k, typ):
        if not self._alive(k):
            return None
        v = self.data[k]
        if not isinstance(v, typ):
            raise StorageError(f"WRONGTYPE {k}")
        return v

    async def pipeline(self, commands):
        return [await self.execute(*c) for c in commands]

    async def execute(self, *args):  # noqa: C901 — محاكاة بسيطة
        cmd = str(args[0]).upper()
        a = [str(x) for x in args[1:]]
        d = self.data

        if cmd == "PING":
            return "PONG"
        if cmd == "GET":
            v = self._get(a[0], str)
            return v
        if cmd == "SET":
            k, v = a[0], a[1]
            opts = [x.upper() for x in a[2:]]
            if "NX" in opts and self._alive(k):
                return None
            d[k] = v
            self.expiry.pop(k, None)
            if "EX" in opts:
                self.expiry[k] = time.time() + int(a[2 + opts.index("EX") + 1])
            return "OK"
        if cmd == "DEL":
            n = 0
            for k in a:
                if self._alive(k):
                    d.pop(k, None); self.expiry.pop(k, None); n += 1
            return n
        if cmd == "EXISTS":
            return sum(1 for k in a if self._alive(k))
        if cmd == "EXPIRE":
            if self._alive(a[0]):
                self.expiry[a[0]] = time.time() + int(a[1]); return 1
            return 0
        if cmd == "INCR" or cmd == "INCRBY":
            by = int(a[1]) if cmd == "INCRBY" else 1
            v = int(self._get(a[0], str) or 0) + by
            d[a[0]] = str(v)
            return v
        if cmd == "TYPE":
            if not self._alive(a[0]):
                return "none"
            v = d[a[0]]
            return {str: "string", set: "set", dict: "hash", list: "list"}.get(
                type(v), "zset" if isinstance(v, _ZSet) else "none")
        if cmd == "KEYS":
            return [k for k in list(d) if self._alive(k) and fnmatch.fnmatchcase(k, a[0])]

        # Sets
        if cmd == "SADD":
            s = self._get(a[0], set)
            if s is None:
                s = d[a[0]] = set()
            n = len(set(a[1:]) - s); s.update(a[1:]); return n
        if cmd == "SREM":
            s = self._get(a[0], set) or set()
            n = len(s & set(a[1:])); s.difference_update(a[1:]); return n
        if cmd == "SMEMBERS":
            return list(self._get(a[0], set) or [])
        if cmd == "SISMEMBER":
            return 1 if a[1] in (self._get(a[0], set) or set()) else 0
        if cmd == "SCARD":
            return len(self._get(a[0], set) or [])

        # Hashes
        if cmd == "HSET":
            h = self._get(a[0], dict)
            if h is None:
                h = d[a[0]] = {}
            n = 0
            for i in range(1, len(a), 2):
                n += a[i] not in h
                h[a[i]] = a[i + 1]
            return n
        if cmd == "HGET":
            return (self._get(a[0], dict) or {}).get(a[1])
        if cmd == "HGETALL":
            h = self._get(a[0], dict) or {}
            out = []
            for k, v in h.items():
                out += [k, v]
            return out
        if cmd == "HDEL":
            h = self._get(a[0], dict) or {}
            return sum(1 for k in a[1:] if h.pop(k, None) is not None)
        if cmd == "HINCRBY":
            h = self._get(a[0], dict)
            if h is None:
                h = d[a[0]] = {}
            h[a[1]] = str(int(h.get(a[1], 0)) + int(a[2]))
            return int(h[a[1]])
        if cmd == "HLEN":
            return len(self._get(a[0], dict) or {})

        # Sorted sets
        if cmd in ("ZADD", "ZINCRBY"):
            z = self._get(a[0], _ZSet)
            if z is None:
                z = d[a[0]] = _ZSet()
            if cmd == "ZINCRBY":
                z[a[2]] = z.get(a[2], 0) + float(a[1]); return str(z[a[2]])
            for i in range(1, len(a), 2):
                z[a[i + 1]] = float(a[i])
            return 1
        if cmd == "ZSCORE":
            z = self._get(a[0], _ZSet) or {}
            return str(z[a[1]]) if a[1] in z else None
        if cmd in ("ZREVRANGE", "ZRANGE"):
            z = self._get(a[0], _ZSet) or {}
            items = sorted(z.items(), key=lambda x: (x[1], x[0]), reverse=(cmd == "ZREVRANGE"))
            start, stop = int(a[1]), int(a[2])
            stop = len(items) - 1 if stop == -1 else stop
            items = items[start:stop + 1]
            if len(a) > 3 and a[3].upper() == "WITHSCORES":
                out = []
                for m, s in items:
                    out += [m, str(s)]
                return out
            return [m for m, _ in items]
        if cmd == "ZREVRANK":
            z = self._get(a[0], _ZSet) or {}
            if a[1] not in z:
                return None
            items = sorted(z.items(), key=lambda x: (x[1], x[0]), reverse=True)
            return [m for m, _ in items].index(a[1])
        if cmd in ("ZCOUNT", "ZRANGEBYSCORE"):
            z = self._get(a[0], _ZSet) or {}
            lo = float("-inf") if a[1] == "-inf" else float(a[1])
            hi = float("inf") if a[2] in ("+inf", "inf") else float(a[2])
            items = sorted(((m, s) for m, s in z.items() if lo <= s <= hi), key=lambda x: (x[1], x[0]))
            if cmd == "ZCOUNT":
                return len(items)
            if "LIMIT" in [x.upper() for x in a[3:]]:
                i = [x.upper() for x in a].index("LIMIT")
                off, cnt = int(a[i + 1]), int(a[i + 2])
                items = items[off:off + cnt]
            return [m for m, _ in items]
        if cmd == "ZCARD":
            return len(self._get(a[0], _ZSet) or {})
        if cmd == "ZREM":
            z = self._get(a[0], _ZSet) or {}
            return sum(1 for m in a[1:] if z.pop(m, None) is not None)

        # Lists
        if cmd == "LPUSH":
            lst = self._get(a[0], list)
            if lst is None:
                lst = d[a[0]] = []
            for v in a[1:]:
                lst.insert(0, v)
            return len(lst)
        if cmd == "RPUSH":
            lst = self._get(a[0], list)
            if lst is None:
                lst = d[a[0]] = []
            lst.extend(a[1:]); return len(lst)
        if cmd == "LRANGE":
            lst = self._get(a[0], list) or []
            start, stop = int(a[1]), int(a[2])
            stop = len(lst) - 1 if stop == -1 else stop
            return lst[start:stop + 1]
        if cmd == "LTRIM":
            lst = self._get(a[0], list)
            if lst is not None:
                start, stop = int(a[1]), int(a[2])
                stop = len(lst) - 1 if stop == -1 else stop
                d[a[0]] = lst[start:stop + 1]
            return "OK"
        if cmd == "LREM":
            lst = self._get(a[0], list) or []
            before = len(lst)
            d[a[0]] = [x for x in lst if x != a[2]] if lst else lst
            return before - len(d[a[0]]) if lst else 0
        if cmd == "LLEN":
            return len(self._get(a[0], list) or [])
        if cmd == "LINDEX":
            lst = self._get(a[0], list) or []
            i = int(a[1])
            return lst[i] if -len(lst) <= i < len(lst) else None
        if cmd == "LSET":
            lst = self._get(a[0], list)
            lst[int(a[1])] = a[2]
            return "OK"

        raise StorageError(f"MemoryBackend: unsupported {cmd}")

    async def close(self):
        pass


class _ZSet(dict):
    pass


def pairs_of(res) -> list[tuple]:
    """يقبل ردّ WITHSCORES بالشكلين: مسطّح [m, s, m, s] (Upstash/RESP2)
    أو أزواج [[m, s], ...] (RESP3)."""
    if not res:
        return []
    if isinstance(res[0], (list, tuple)):
        return [(x[0], x[1]) for x in res]
    return [(res[i], res[i + 1]) for i in range(0, len(res), 2)]


# ────────────────────────────────────────────────────────────────
#  واجهة مريحة فوق الأوامر الخام
# ────────────────────────────────────────────────────────────────

class Store:
    def __init__(self, backend):
        self.b = backend
        self.p = config.KEY_PREFIX

    @property
    def backend_name(self):
        return self.b.name

    def k(self, *parts) -> str:
        return self.p + ":".join(str(x) for x in parts)

    async def raw(self, *args):
        return await self.b.execute(*args)

    async def pipe(self, commands):
        return await self.b.pipeline(commands)

    # ── JSON ──
    async def get_json(self, key, default=None):
        v = await self.raw("GET", key)
        if v is None:
            return default
        try:
            return json.loads(v)
        except Exception:
            log.warning("bad json in %s", key)
            return default

    async def set_json(self, key, value, ex: int | None = None):
        args = ["SET", key, json.dumps(value, ensure_ascii=False)]
        if ex:
            args += ["EX", ex]
        return await self.raw(*args)

    # ── قيم بسيطة ──
    async def get(self, key):
        return await self.raw("GET", key)

    async def set(self, key, value, ex: int | None = None, nx: bool = False):
        args = ["SET", key, value]
        if nx:
            args.append("NX")
        if ex:
            args += ["EX", ex]
        return await self.raw(*args)

    async def delete(self, *keys):
        return await self.raw("DEL", *keys) if keys else 0

    async def exists(self, key) -> bool:
        return bool(await self.raw("EXISTS", key))

    async def incr(self, key, ex: int | None = None) -> int:
        if ex:
            res = await self.pipe([["INCR", key], ["EXPIRE", key, ex]])
            return int(res[0])
        return int(await self.raw("INCR", key))

    # ── Set ──
    async def sadd(self, key, *members):
        return await self.raw("SADD", key, *members) if members else 0

    async def srem(self, key, *members):
        return await self.raw("SREM", key, *members) if members else 0

    async def smembers(self, key) -> set:
        return set(await self.raw("SMEMBERS", key) or [])

    async def sismember(self, key, member) -> bool:
        return bool(await self.raw("SISMEMBER", key, member))

    async def scard(self, key) -> int:
        return int(await self.raw("SCARD", key) or 0)

    # ── Hash ──
    async def hset(self, key, mapping: dict):
        if not mapping:
            return 0
        flat = []
        for f, v in mapping.items():
            flat += [f, v]
        return await self.raw("HSET", key, *flat)

    async def hget(self, key, field):
        return await self.raw("HGET", key, field)

    async def hgetall(self, key) -> dict:
        res = await self.raw("HGETALL", key) or []
        if isinstance(res, dict):
            return res
        return {res[i]: res[i + 1] for i in range(0, len(res), 2)}

    async def hdel(self, key, *fields):
        return await self.raw("HDEL", key, *fields) if fields else 0

    async def hincrby(self, key, field, by=1) -> int:
        return int(await self.raw("HINCRBY", key, field, by))

    # ── Sorted set ──
    async def zincrby(self, key, by, member) -> float:
        return float(await self.raw("ZINCRBY", key, by, member))

    async def zscore(self, key, member) -> float | None:
        v = await self.raw("ZSCORE", key, member)
        return float(v) if v is not None else None

    async def zrevrank(self, key, member):
        v = await self.raw("ZREVRANK", key, member)
        return int(v) if v is not None else None

    async def zrevrange_withscores(self, key, start, stop):
        res = await self.raw("ZREVRANGE", key, start, stop, "WITHSCORES") or []
        return [(m, float(s)) for m, s in pairs_of(res)]

    async def zcount(self, key, lo="-inf", hi="+inf") -> int:
        return int(await self.raw("ZCOUNT", key, lo, hi) or 0)

    async def zrangebyscore(self, key, lo="-inf", hi="+inf", offset=0, count=50) -> list:
        return await self.raw("ZRANGEBYSCORE", key, lo, hi, "LIMIT", offset, count) or []

    async def zcard(self, key) -> int:
        return int(await self.raw("ZCARD", key) or 0)

    # ── List ──
    async def lpush_capped(self, key, value, cap: int, dedupe: bool = False):
        cmds = []
        if dedupe:
            cmds.append(["LREM", key, 0, value])
        cmds += [["LPUSH", key, value], ["LTRIM", key, 0, cap - 1]]
        return await self.pipe(cmds)

    async def lrange(self, key, start=0, stop=-1) -> list:
        return await self.raw("LRANGE", key, start, stop) or []

    async def close(self):
        await self.b.close()


def make_store() -> Store:
    if config.UPSTASH_URL and config.UPSTASH_TOKEN:
        return Store(UpstashBackend(config.UPSTASH_URL, config.UPSTASH_TOKEN))
    log.warning("⚠️ Upstash غير مضبوط — تخزين مؤقت في الذاكرة (سيُمحى عند إعادة التشغيل)")
    return Store(MemoryBackend())


# نسخة واحدة مشتركة لكل البوت
store: Store = make_store()

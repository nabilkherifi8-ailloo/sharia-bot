# ================================================================
#  backup.py — النسخ الاحتياطي والاسترجاع لكل بيانات البوت
# ================================================================

import io
import json
from datetime import datetime

from .storage import store, pairs_of
from . import config, catalog, content, users

# مفاتيح مؤقتة لا داعي لنسخها
SKIP_PATTERNS = (":ai:", ":aistat:", ":sent:", ":dau:")


async def dump() -> dict:
    keys = await store.raw("KEYS", store.k("*")) or []
    keys = sorted(k for k in keys if not any(p in k for p in SKIP_PATTERNS))
    types = await store.pipe([["TYPE", k] for k in keys]) if keys else []
    cmds = []
    for k, t in zip(keys, types):
        cmds.append({
            "string": ["GET", k], "set": ["SMEMBERS", k], "hash": ["HGETALL", k],
            "list": ["LRANGE", k, 0, -1], "zset": ["ZRANGE", k, 0, -1, "WITHSCORES"],
        }.get(t, ["GET", k]))
    vals = []
    for i in range(0, len(cmds), 200):
        vals += await store.pipe(cmds[i:i + 200])
    data = {}
    for k, t, v in zip(keys, types, vals):
        if t == "hash" and isinstance(v, list):  # Upstash يعيد HGETALL مسطّحاً
            v = {v[i]: v[i + 1] for i in range(0, len(v), 2)}
        if t == "zset" and isinstance(v, list):
            v = [[m, str(sc)] for m, sc in pairs_of(v)]
        data[k] = {"t": t, "v": v}
    return {"format": "sharia-bot-backup", "version": 1,
            "created": datetime.now(config.TZ).isoformat(), "keys": data}


async def dump_file() -> tuple[io.BytesIO, str, dict]:
    d = await dump()
    raw = json.dumps(d, ensure_ascii=False).encode("utf-8")
    name = f"backup-{datetime.now(config.TZ).strftime('%Y%m%d-%H%M')}.json"
    bio = io.BytesIO(raw)
    bio.name = name
    stats = {"keys": len(d["keys"]), "size_kb": round(len(raw) / 1024, 1)}
    return bio, name, stats


def validate(d) -> str | None:
    if not isinstance(d, dict) or d.get("format") != "sharia-bot-backup":
        return "الملف ليس نسخة احتياطية صالحة لهذا البوت."
    if not isinstance(d.get("keys"), dict):
        return "بنية الملف تالفة."
    return None


async def restore(d: dict) -> int:
    """يستبدل البيانات الحالية بمحتوى النسخة. يعيد عدد المفاتيح."""
    cmds = []
    for k, item in d["keys"].items():
        if not k.startswith(config.KEY_PREFIX):
            continue
        t, v = item["t"], item["v"]
        cmds.append(["DEL", k])
        if t == "string" and v is not None:
            cmds.append(["SET", k, v])
        elif t == "set" and v:
            cmds.append(["SADD", k, *v])
        elif t == "hash" and v:
            flat = []
            for f, x in v.items():
                flat += [f, x]
            cmds.append(["HSET", k, *flat])
        elif t == "list" and v:
            cmds.append(["RPUSH", k, *v])
        elif t == "zset" and v:
            flat = []
            for m, s in v:
                flat += [s, m]
            cmds.append(["ZADD", k, *flat])
    for i in range(0, len(cmds), 100):
        await store.pipe(cmds[i:i + 100])
    # إعادة تحميل كل ما في الذاكرة
    await catalog.load(force=True)
    content.reset_caches()
    users.reset_caches()
    from . import mutoon
    mutoon.reset_cache()
    from . import library
    library.reset_cache()
    await library.load()
    return len(d["keys"])

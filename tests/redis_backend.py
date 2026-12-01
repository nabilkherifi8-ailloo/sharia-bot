"""واجهة Redis حقيقية للاختبار: ترسل الأوامر خاماً وتعيد الرد خاماً
(كما يفعل Upstash REST تماماً) لاكتشاف أي اختلاف عن المحاكي."""

import redis.asyncio as aioredis
from redis.asyncio.connection import Connection


class RawRedisBackend:
    name = "Redis(test)"

    def __init__(self, port=6399):
        self.conn = Connection(host="127.0.0.1", port=port, decode_responses=True, protocol=2)

    async def execute(self, *args):
        await self.conn.send_command(*[str(a) for a in args])
        res = await self.conn.read_response()
        if isinstance(res, aioredis.ResponseError):
            raise res
        return res

    async def pipeline(self, commands):
        return [await self.execute(*c) for c in commands]

    async def close(self):
        await self.conn.disconnect()

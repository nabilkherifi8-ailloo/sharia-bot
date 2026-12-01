"""محاكي Upstash REST: يستقبل الطلبات بنفس صيغة Upstash ويمررها لـ Redis حقيقي.
يختبر كود UpstashBackend (صيغة الطلب، /pipeline، الترويسات، الأخطاء)."""

import json

import httpx
import redis

from app.storage import UpstashBackend


def make_backend(port: int, token="test-token") -> UpstashBackend:
    r = redis.Redis(port=port, decode_responses=True, protocol=2)

    def run(cmd):
        try:
            return {"result": _raw(r, cmd)}
        except redis.ResponseError as e:
            return {"error": str(e)}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("authorization") != f"Bearer {token}":
            return httpx.Response(401, json={"error": "Unauthorized"})
        body = json.loads(request.content)
        if request.url.path.endswith("/pipeline"):
            return httpx.Response(200, json=[run(c) for c in body])
        res = run(body)
        return httpx.Response(400 if "error" in res else 200, json=res)

    b = UpstashBackend("https://emu.upstash.io", token)
    b.client = httpx.AsyncClient(transport=httpx.MockTransport(handler),
                                 headers={"Authorization": f"Bearer {token}"})
    return b


def _raw(r, cmd):
    conn = r.connection_pool.get_connection("_")
    try:
        conn.send_command(*cmd)
        res = conn.read_response()
        if isinstance(res, redis.ResponseError):
            raise res
        return res
    finally:
        r.connection_pool.release(conn)

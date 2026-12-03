"""خادم تيليغرام وهمي للاختبار: يعترض كل نداءات Bot API ويسجّلها."""

import json
import time
import itertools

from telegram.request import BaseRequest

BOT_ID = 999000


class FakeTelegram(BaseRequest):
    def __init__(self):
        self.calls = []          # [(method, params)]
        self.msg_ids = itertools.count(1000)
        self.messages = {}       # message_id -> message dict (آخر حالة)

    async def initialize(self):
        pass

    async def shutdown(self):
        pass

    @property
    def read_timeout(self):
        return 5

    def _msg(self, chat_id, text=None, reply_markup=None, mid=None, **extra):
        mid = mid or next(self.msg_ids)
        chat_type = "private" if int(chat_id) > 0 else "supergroup"
        m = {"message_id": mid, "date": int(time.time()),
             "chat": {"id": int(chat_id), "type": chat_type},
             "from": {"id": BOT_ID, "is_bot": True, "first_name": "Bot"}}
        if text is not None:
            m["text"] = text
        if reply_markup:
            m["reply_markup"] = json.loads(reply_markup) if isinstance(reply_markup, str) else reply_markup
        m.update(extra)
        self.messages[mid] = m
        return m

    async def do_request(self, url, method, request_data=None, read_timeout=None,
                         write_timeout=None, connect_timeout=None, pool_timeout=None):
        if "/file/bot" in url:  # تنزيل ملف
            return 200, b"%PDF-1.4 fake lesson content"
        api = url.rsplit("/", 1)[-1]
        params = dict(request_data.parameters) if request_data else {}
        self.calls.append((api, params))
        # كما يفعل تيليغرام: parse_mode يجب أن يكون نصاً معروفاً
        pm = params.get("parse_mode")
        if pm is not None and pm not in ("HTML", "Markdown", "MarkdownV2"):
            return 400, json.dumps({"ok": False, "error_code": 400,
                                    "description": "Bad Request: unsupported parse_mode"}).encode()
        res = True
        if api == "getMe":
            res = {"id": BOT_ID, "is_bot": True, "first_name": "Bot", "username": "test_bot",
                   "can_join_groups": True, "can_read_all_group_messages": False,
                   "supports_inline_queries": False}
        elif api in ("sendMessage",):
            res = self._msg(params["chat_id"], params.get("text"), params.get("reply_markup"))
        elif api == "sendDocument":
            res = self._msg(params["chat_id"], None, params.get("reply_markup"),
                            caption=params.get("caption"),
                            document={"file_id": f"DOC{next(self.msg_ids)}", "file_unique_id": "U"})
        elif api == "sendVoice":
            res = self._msg(params["chat_id"], None, params.get("reply_markup"),
                            caption=params.get("caption"),
                            voice={"file_id": f"VOICE{next(self.msg_ids)}", "file_unique_id": "v", "duration": 1})
        elif api == "sendVideo":
            res = self._msg(params["chat_id"], None, params.get("reply_markup"),
                            caption=params.get("caption"),
                            video={"file_id": f"VID{next(self.msg_ids)}", "file_unique_id": "vd",
                                   "width": 1080, "height": 1920, "duration": 137})
        elif api == "copyMessage":
            res = {"message_id": next(self.msg_ids)}
        elif api == "editMessageText":
            mid = int(params["message_id"])
            res = self._msg(params["chat_id"], params.get("text"), params.get("reply_markup"), mid=mid)
        elif api == "editMessageReplyMarkup":
            mid = int(params["message_id"])
            old = self.messages.get(mid, {})
            res = self._msg(params["chat_id"], old.get("text"), params.get("reply_markup"), mid=mid)
        elif api == "getChatMember":
            res = {"status": "left", "user": {"id": int(params["user_id"]), "is_bot": False, "first_name": "x"}}
        elif api == "getFile":
            fid = params["file_id"]
            path = "doc.json" if "json" in fid.lower() else ("docs/f.xlsx" if fid.startswith("XLS") else "documents/f.pdf")
            res = {"file_id": fid, "file_unique_id": "u", "file_size": 10, "file_path": path}
        if isinstance(res, dict) and "message_id" in res:
            self.calls[-1][1]["_mid"] = res["message_id"]
        return 200, json.dumps({"ok": True, "result": res}).encode()

    # ── أدوات للاختبار ──
    def sent_to(self, chat_id):
        return [p for a, p in self.calls
                if a in ("sendMessage", "editMessageText", "sendDocument", "sendVideo", "copyMessage")
                and str(p.get("chat_id")) == str(chat_id)]

    def last_markup_msg(self, chat_id):
        """آخر رسالة (أو تعديل) لهذه المحادثة تحمل أزراراً."""
        for a, p in reversed(self.calls):
            if a in ("sendMessage", "editMessageText", "sendDocument", "editMessageReplyMarkup") \
                    and str(p.get("chat_id")) == str(chat_id) and p.get("reply_markup"):
                return p
        return None

    def reset(self):
        self.calls.clear()

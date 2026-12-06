"""飞书 / Lark 自定义机器人。

官方文档：
- 自定义机器人使用指南（签名校验、消息格式）：https://open.feishu.cn/document/client-docs/bot-v3/add-custom-bot
- 消息卡片（interactive）：https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/feishu-cards/card-overview

签名：string_to_sign = f"{timestamp}\\n{secret}"，以它为 HMAC-SHA256 的密钥对空串计算摘要，再 Base64；
timestamp 为秒级时间戳，与 sign 一起放进请求体。成功时返回 {"code": 0, ...}。
"""
import base64
import hashlib
import hmac

HOSTS = ("open.feishu.cn", "open.larksuite.com")
PATH_PREFIX = "/open-apis/bot/v2/hook/"


def sign(secret, timestamp):
    key = f"{timestamp}\n{secret}".encode()
    return base64.b64encode(hmac.new(key, b"", hashlib.sha256).digest()).decode()


def build(url, secret, msg, now):
    elements = [{"tag": "markdown", "content": "\n".join(f"- {p}" for p in msg["points"]) or msg["title"]}]
    if msg.get("evidence"):
        elements.append({"tag": "note", "elements": [{"tag": "plain_text", "content": msg["evidence"]}]})
    elements.append({"tag": "action", "actions": [{"tag": "button", "type": "primary",
                                                   "text": {"tag": "plain_text", "content": "在 TeamAgent 中处理"},
                                                   "url": msg["link"]}]})
    body = {"msg_type": "interactive",
            "card": {"config": {"wide_screen_mode": True},
                     "header": {"template": {"high": "red", "warn": "orange"}.get(msg.get("severity"), "blue"),
                                "title": {"tag": "plain_text", "content": msg["title"]}},
                     "elements": elements}}
    if secret:
        ts = str(int(now))
        body.update(timestamp=ts, sign=sign(secret, ts))
    return url, body


def succeeded(resp):
    return isinstance(resp, dict) and (resp.get("code") == 0 or resp.get("StatusCode") == 0)

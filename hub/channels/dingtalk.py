"""钉钉自定义机器人。

官方文档：
- 自定义机器人安全设置（加签）：https://open.dingtalk.com/document/robots/customize-robot-security-settings
- 自定义机器人发送消息的消息类型（ActionCard / Markdown）：https://open.dingtalk.com/document/robots/custom-robot-access

加签：string_to_sign = f"{timestamp}\\n{secret}"，以 secret 为密钥做 HMAC-SHA256，Base64 后再 URL 编码；
timestamp 为毫秒时间戳，timestamp 与 sign 追加在 Webhook 地址的查询参数里。成功时返回 {"errcode": 0, ...}。
"""
import base64
import hashlib
import hmac
from urllib.parse import quote_plus

HOSTS = ("oapi.dingtalk.com",)
PATH_PREFIX = "/robot/send"


def sign(secret, timestamp_ms):
    raw = hmac.new(secret.encode(), f"{timestamp_ms}\n{secret}".encode(), hashlib.sha256).digest()
    return quote_plus(base64.b64encode(raw).decode())


def build(url, secret, msg, now):
    text = f"### {msg['title']}\n\n" + "\n".join(f"- {p}" for p in msg["points"])
    if msg.get("evidence"):
        text += f"\n\n> {msg['evidence']}"
    text += "\n\n来自 TeamAgent"   # 机器人的「自定义关键词」填 TeamAgent 即可，不必再配置加签
    body = {"msgtype": "actionCard",
            "actionCard": {"title": msg["title"], "text": text, "btnOrientation": "0",
                           "singleTitle": "在 TeamAgent 中处理", "singleURL": msg["link"]}}
    if secret:
        ts = str(int(now * 1000))
        url = f"{url}&timestamp={ts}&sign={sign(secret, ts)}"
    return url, body


def succeeded(resp):
    return isinstance(resp, dict) and resp.get("errcode") == 0

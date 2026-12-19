"""企业微信群机器人。

官方文档：
- 群机器人配置说明（Markdown / 模板卡片消息格式）：https://developer.work.weixin.qq.com/document/path/91770

企业微信群机器人不使用签名，Webhook 地址中的 key 即凭据（按密钥保存，只写不读）。
使用 Markdown 消息，正文末尾附“在 TeamAgent 中处理”链接。成功时返回 {"errcode": 0, ...}。
"""
HOSTS = ("qyapi.weixin.qq.com",)
PATH_PREFIX = "/cgi-bin/webhook/send"
COLORS = {"high": "warning", "warn": "comment"}


def build(url, secret, msg, now):
    color = COLORS.get(msg.get("severity"), "info")
    lines = [f"### <font color=\"{color}\">{msg['title']}</font>"] + [f"> {p}" for p in msg["points"]]
    if msg.get("evidence"):
        lines.append(f"依据：{msg['evidence']}")
    lines.append(f"[在 TeamAgent 中处理]({msg['link']})")
    return url, {"msgtype": "markdown", "markdown": {"content": "\n".join(lines)[:4000]}}


def succeeded(resp):
    return isinstance(resp, dict) and resp.get("errcode") == 0

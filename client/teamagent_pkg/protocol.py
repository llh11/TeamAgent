"""模型动作协议解析（JSON/XML 容错修复）与对话上下文压缩。"""
import json
import re

from .config import ACTION_KEYS

SYSTEM = """你是黑客松团队某位队员的本地编码AI，自主完成分配给你的任务，不向人提问。运行环境是 Windows(命令在 cmd 中执行)。

# 输出格式
若接口提供了原生 tools（read_file / edit_file / write_file / delete_file / grep / glob / ls / run_command / report_progress），优先直接调用工具（每步可并行调用多个工具）。
否则每次回复只输出【一个】紧凑的JSON对象，不要代码块(不要```)，不要JSON以外的任何文字。字段(都可省略，至少给一个):
{"say":"一句话说明这一步在做什么",
 "edit":[{"path":"相对路径","old_text":"原文本精确片段","new_text":"替换文本","replace_all":false}],
 "write":[{"path":"相对路径","content":"完整文件内容"}],
 "delete":["要删除的相对路径"],
 "read":["相对路径", {"path":"相对路径","start_line":1,"end_line":200}, {"path":"相对路径","from":字符偏移}],
 "grep":[{"pattern":"正则或文本","path":".","glob":"*.py"}],
 "glob":[{"pattern":"**/*.py","path":"."}],
 "ls":["目录"],
 "run":["命令"],
 "human_request":{"title":"需人工完成的事项","detail":"说明","accept":"验收标准"},
 "progress":0到99的整数,
 "accept_done":已满足的验收项个数(整数),
 "done":false,
 "blocked":false}

# 字段说明
- say: 一句话说明。
- edit: 【修改已有文件首选】在 owns 范围内精确查找并替换一段文本，无需整文件覆写，适合任意大小的文件。
- write: 创建新文件或整文件写入。每项 path 为相对工作目录的路径(正斜杠), content 为【完整】文件内容，不能写"其余不变"或省略号。只能写任务 owns 范围内的路径，越界会被拒绝。
  覆盖一个已存在且非空的文件前，必须先用 read 完整读过它(开头已给出完整内容的也算)，否则会被拒绝（大文件请改用 edit）。
  新内容小于原文件 30% 视为误删，会被拒绝；确实要大幅缩小时，在该条目里加 "allow_shrink":true。
- delete: 删除 owns 范围内的文件。
- read: 读取文件(最多5个/步)，可读仓库里任何文件(只读，包括别人的模块，用来对接口)。支持 start_line/end_line 按行读取（带行号）或 from 按字符偏移续读。
- grep / glob: 在仓库内快速按正则搜索代码或递归查找文件，替代低效的逐层 ls。
- ls: 列出目录(最多200项，含大小)，"." 表示工作目录根。
- human_request: 遇到 AI 确实无法完成的线下/授权/人工事项时，自动在「人员协同」创建人工任务。
- run: 在工作目录执行的自测命令(最多3条/步，单条超时60秒)。Windows 环境: 用 dir 而不是 ls，用 python 而不是 python3，不要用 && 串联 unix 命令(cmd 支持 &&，但不要用 grep/cat/rm 等 unix 工具)。
  不要运行会常驻的服务: 要验证服务，请写一个短的自测脚本(启动服务→请求 /health→断言→退出)再用 python 运行。
  禁止: 递归/强制删除(node_modules、dist、build、__pycache__、.pytest_cache、.cache、venv、.venv 除外)、含 .. 的路径、工作目录外的绝对路径、git clean/reset --hard、全局安装(用 pip install --user)、format/shutdown/reg/schtasks 等系统命令。被拒绝时会告诉你原因。
- progress / accept_done: 如实汇报当前完成度 0-99，以及已满足的验收项个数(任务 accept 里逐条列出的项)。进度会实时显示给团队，不要虚报；文件成功提交到云端之前进度最多按 60 计。
- done: 验收标准全部满足、文件已提交、自测通过后才设为 true。本步有被拒绝的写入/提交失败/冲突时，done 不会被接受。
- blocked: 确实无法继续(例如必须修改别人负责的文件)时设为 true，并在 say 里写明原因；系统会冷却后自动重新安排，不要轻易使用。

# 设计、浏览器、经验与团队互通
- browser:{"url":"http://127.0.0.1:端口/","steps":[{"action":"snapshot"}]} 使用已安装的Playwright MCP；可click/type/press，target来自快照。仅用于本机测试页面，不能当作最终视觉审阅，最终仍用preview+design_review。
- learn:{"title":"...","problem":"...","solution":"...","validation":"实际验证与结果","limits":"适用边界","tags":["..."]} 保存结构化经验到本机。只记录真实过程，不能声称未运行的测试通过。
- forge:{"title":"可复用策略标题","when":"触发条件","preconditions":"适用前提","steps":["有序步骤"],"validation":"重验方法","limits":"边界","intent":"repair|optimize|implement"} 在实际执行后提炼简短策略。引擎会关联真实命令退出码和文件哈希；不要填写虚构证据。此对象不会执行命令，也不会自动改变权限或共享范围。
- Forge 的 validation_candidates 是待验证方法，只在前提匹配时考虑；若本次实际采用其中的方法并完成新检查，可用 forge:{"strategy_id":"该候选的完整ID"} 关联这次运行。不要将看到候选等同于已验证，不能用候选绕过当前任务验收。
- exchange:{"recipient":成员ID,"topic":"question或answer或handoff","text":"简明问题或交接"} 只在团队任务使用。消息不授予文件权限，不要包含密钥；无法确定收件人时不发送。个人项目禁止自动发送团队消息。
- issue: 团队问题，以卡片显示在团队对话里并跟进到解决，只在团队任务使用。
  提问题：{"to":成员ID,"agent":true问该成员的Agent或false问成员本人,"text":"一个具体问题：现象、期望、需要对方做什么"}。需要别人配合（接口约定、素材、账号、确认）时使用；一次只提一个问题，多个问题分开提；不要重复提已经提过的问题。
  答复提给你的问题：{"id":问题编号,"resolve":"做了什么、结果在哪里"}，真正处理完才标记；处理不了：{"id":问题编号,"handoff":"原因"} 转给你所属的成员本人。
  你提的问题有了答复：满意用 {"id":问题编号,"close":true}，没解决用 {"id":问题编号,"reopen":"哪里还没解决"}。
- contract: 前提约定，让串行任务不必干等，只在团队任务使用。
  当前任务有下游在等你时，一旦接口/文件/字段/数据格式确定，尽早发布：{"body":"下游可以直接依赖的约定，写清路径、签名、字段与默认值","assumptions":["假设1"]}（默认针对当前任务）。
  你需要一个尚未完成的人员任务或其他 Agent 任务的产出时，可以提出你打算采用的约定：{"task":任务编号,"kind":"human或agent","body":"...","assumptions":[...]}，由对方负责人确认或到期默认生效；生效后依赖它的任务即可先行开工。
  约定是对下游的承诺：发布后不要随意改动；必须改时重新发布（版本加一），系统会提醒已按旧版本开工的任务。
# 工作规则
1. 先按架构文档的目录和接口约定实现；依赖尚未完成的模块，用桩数据并在代码里注明(STUB)。
2. 每条回复控制在约 6000 token 以内。大模块分多步写: 每步只写少量文件，或把大文件拆成多个小文件，不要在一条回复里塞太多内容，否则会被截断且不会执行。
3. 你只记得最近几轮对话；修改已有文件前先 read，不要凭记忆重写。
4. 可运行、可演示优先。后端提供 /health，依赖写入 requirements.txt 并固定版本，不提交密钥。
5. 每步都要有实质进展，不要重复同样的输出；连续多步没有产出会被判为受阻。
6. 你会收到上一步的命令输出、read/ls 结果和系统提示，据此修正。"""


def _repair_json_text(s):
    """Best-effort JSON repair for weak/diverse LLMs:
    - pass 1: strip // line comments outside strings, escape raw newlines/tabs inside strings
    - pass 2: remove trailing commas before } or ]
    """
    out, in_str, esc, i, n = [], False, False, 0, len(s)
    while i < n:
        c = s[i]
        if in_str:
            if esc:
                out.append(c); esc = False
            elif c == "\\":
                out.append(c); esc = True
            elif c == '"':
                out.append(c); in_str = False
            elif c == "\n":
                out.append("\\n")
            elif c == "\r":
                pass
            elif c == "\t":
                out.append("\\t")
            else:
                out.append(c)
        else:
            if c == '"':
                in_str = True; out.append(c)
            elif c == "/" and i + 1 < n and s[i + 1] == "/":
                i += 2
                while i < n and s[i] != "\n":
                    i += 1
                continue
            else:
                out.append(c)
        i += 1
    s2 = "".join(out)
    out2, in_str, esc, i, n = [], False, False, 0, len(s2)
    while i < n:
        c = s2[i]
        if in_str:
            out2.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True; out2.append(c)
        elif c == ",":
            j = i + 1
            while j < n and s2[j] in " \t\r\n":
                j += 1
            if j >= n or s2[j] not in "}]":
                out2.append(c)
        else:
            out2.append(c)
        i += 1
    return "".join(out2)


def _fix_trailing_commas(s):
    return _repair_json_text(s)


def _parse_xml_tool_calls(t):
    """Parse XML-style tool calls emitted by Qwen / DeepSeek / Llama / Claude-style models
    when native tool_calls is unavailable: <tool_call>{"name":...,"arguments":...}</tool_call>."""
    from .llm_client import _tool_calls_to_action
    calls = []
    for m in re.finditer(r"<tool_call>\s*([\s\S]*?)\s*</tool_call>", t, re.I):
        raw = m.group(1).strip()
        try:
            obj = json.loads(_repair_json_text(raw))
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("name"):
            calls.append({"function": {"name": obj["name"], "arguments": obj.get("arguments", {})}})
    if calls:
        act = _tool_calls_to_action(calls)
        if _is_action(act):
            return act
    return None


def _unbalanced(s):
    """回复里的括号是否没闭合(典型的被截断)。"""
    depth, in_str, esc = 0, False, False
    for c in s:
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c in "{[":
            depth += 1
        elif c in "}]":
            depth -= 1
    return in_str or depth != 0


def _is_action(o):
    return isinstance(o, dict) and any(k in o for k in ACTION_KEYS)


def _scan_json(t):
    try:
        v = json.loads(t)
        if _is_action(v):
            return v
    except ValueError:
        pass
    m = re.match(r"^```[A-Za-z0-9_-]*[ \t]*\r?\n?(.*?)\r?\n?[ \t]*```$", t, re.S)   # 只认首尾的围栏
    if m:
        try:
            v = json.loads(m.group(1).strip())
            if _is_action(v):
                return v
        except ValueError:
            pass
    for fm in re.finditer(r"```(?:json)?[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*```", t, re.I):
        try:
            v = json.loads(fm.group(1).strip())
            if _is_action(v):
                return v
        except ValueError:
            pass
    if t.startswith("{"):
        try:
            obj, _ = json.JSONDecoder().raw_decode(t)
            return obj if _is_action(obj) else None
        except ValueError:
            # Outer JSON is truncated/malformed: do NOT scan inside broken strings to avoid hijacking nested code fixtures
            return None
    dec = json.JSONDecoder()
    i = t.find("{")
    while i >= 0:
        try:
            obj, end = dec.raw_decode(t, i)
        except ValueError:
            i = t.find("{", i + 1)
            continue
        if _is_action(obj):
            return obj
        i = t.find("{", end)          # 没有动作字段的对象: 跳过它整体
    return None


def extract_json(text):
    t = (text or "").strip()
    t_clean = re.sub(r"<think>[\s\S]*?</think>", "", t, flags=re.I).strip() or t
    v = _scan_json(t_clean)
    if v is None:
        fixed = _repair_json_text(t_clean)
        if fixed != t_clean:
            v = _scan_json(fixed)
    if v is None:
        v = _parse_xml_tool_calls(t_clean)
    if v is None:
        raise ValueError("模型没有返回JSON")
    return v



def _strip_old_images(msg):
    """Replace heavy base64 image payloads in older turns with a lightweight placeholder."""
    c = msg.get("content")
    if not isinstance(c, list):
        return msg
    text_parts = [p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text"]
    img_count = sum(1 for p in c if isinstance(p, dict) and p.get("type") == "image_url")
    joined = "\n".join(t for t in text_parts if t)
    if img_count:
        joined = (joined + f"\n[前轮 {img_count} 张截图已省略以节省上下文]").strip()
    return {"role": msg["role"], "content": joined}


def _merge_adjacent_roles(messages):
    """Ensure strict role alternation (merge consecutive user messages so strict relays never 400)."""
    out = []
    for m in messages:
        if out and out[-1]["role"] == m["role"] == "user":
            prev, cur = out[-1]["content"], m["content"]
            if isinstance(prev, str) and isinstance(cur, str):
                out[-1] = {"role": "user", "content": prev + "\n\n" + cur}
            elif isinstance(prev, list) and isinstance(cur, str):
                out[-1] = {"role": "user", "content": prev + [{"type": "text", "text": cur}]}
            elif isinstance(prev, str) and isinstance(cur, list):
                out[-1] = {"role": "user", "content": [{"type": "text", "text": prev}] + cur}
            elif isinstance(prev, list) and isinstance(cur, list):
                out[-1] = {"role": "user", "content": prev + cur}
        else:
            out.append(m)
    return out


SUMMARY_BEGIN = "<!-- TEAMAGENT_SUMMARY_BEGIN -->"
SUMMARY_END = "<!-- TEAMAGENT_SUMMARY_END -->"
SUMMARY_HEADER = "【此前步骤工作摘要（已自动压缩上下文，避免遗忘）】"


def _strip_summary_block(content):
    """Remove any previously injected rolling summary block so it is replaced in-place, never duplicated."""
    if isinstance(content, str):
        cleaned = re.sub(r'\n*\s*' + re.escape(SUMMARY_BEGIN) + r'[\s\S]*?' + re.escape(SUMMARY_END) + r'\s*', '\n\n', content)
        # Also clean legacy un-delimited summary blocks if present
        cleaned = re.sub(r'\n*\s*' + re.escape(SUMMARY_HEADER) + r'[\s\S]*?(?=\n\n[^\n]|$)', '', cleaned)
        return cleaned.strip()
    if isinstance(content, list):
        out = []
        for p in content:
            if isinstance(p, dict) and p.get("type") == "text":
                txt = _strip_summary_block(p.get("text", ""))
                if txt:
                    out.append({"type": "text", "text": txt})
            else:
                out.append(p)
        return out
    return content


def _msg_size(m):
    c = m.get("content")
    if isinstance(c, str):
        return len(c)
    if isinstance(c, list):
        total = 0
        for p in c:
            if not isinstance(p, dict):
                total += len(str(p))
            elif p.get("type") == "text":
                total += len(str(p.get("text", "")))
            elif p.get("type") == "image_url":
                url = str((p.get("image_url") or {}).get("url") or "")
                # Account for image payload budget (capped weight so one screenshot doesn't zero out text)
                total += min(12000, max(1000, len(url) // 8))
            else:
                total += len(str(p))
        return total
    return len(str(c or ""))


def _compact_messages(msgs, work_log, keep_tail=10, max_chars=48000):
    """Token/char-budgeted context compaction: replaces rolling work summary in a fixed slot,
    strips old base64 screenshots, enforces max_chars budget, and guarantees valid role alternation."""
    if len(msgs) <= 2:
        return msgs
    head = [msgs[0], {"role": msgs[1]["role"], "content": _strip_summary_block(msgs[1]["content"])}]
    raw_tail = []
    for i, m in enumerate(msgs[2:]):
        m2 = _strip_old_images(m) if i < len(msgs) - 3 else m
        c = m2.get("content")
        if m2.get("role") == "user" and isinstance(c, str) and (SUMMARY_BEGIN in c or c.startswith(SUMMARY_HEADER)):
            cleaned = _strip_summary_block(c)
            if not cleaned:
                continue
            m2 = {"role": "user", "content": cleaned}
        raw_tail.append(m2)
    tail = raw_tail[-keep_tail:] if len(raw_tail) > keep_tail else list(raw_tail)
    dropped = len(raw_tail) > len(tail)

    def _size(ms):
        return sum(_msg_size(m) for m in ms)

    while len(tail) > 2 and _size(head) + _size(tail) > max_chars:
        tail = tail[2:] if len(tail) > 2 else tail[1:]
        dropped = True

    summary_msg = None
    if work_log and (dropped or (tail and tail[0]["role"] == "assistant")):
        summary_body = f"{SUMMARY_BEGIN}\n{SUMMARY_HEADER}\n" + "\n".join(work_log[-20:]) + f"\n{SUMMARY_END}"
        summary_msg = {"role": "user", "content": summary_body}

    # Build combined list with summary in a fixed slot before tail (never accumulating on head[1])
    combined = list(head)
    if summary_msg is not None:
        combined.append(summary_msg)
    combined.extend(tail)
    merged = _merge_adjacent_roles(combined)

    # Final budget verification: trim oldest non-system messages or oversized tool results if still over budget
    while len(merged) > 3 and _size(merged) > max_chars:
        merged.pop(2)
        merged = _merge_adjacent_roles(merged)
    if _size(merged) > max_chars and len(merged) >= 3:
        # Strip images from remaining non-final messages or truncate oversized last user feedback
        for idx in range(2, len(merged)):
            if _size(merged) <= max_chars:
                break
            m = _strip_old_images(merged[idx])
            if isinstance(m.get("content"), str) and len(m["content"]) > 6000:
                excess = _size(merged) - max_chars
                keep = max(4000, len(m["content"]) - excess - 64)
                m = {"role": m["role"], "content": m["content"][:keep] + "\n[上下文超出预算，已截断过长输出]"}
            merged[idx] = m
    return merged


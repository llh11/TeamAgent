"""本地工作区路径隔离、危险命令拦截与受控子进程执行。"""
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time

import teamctl
from .config import SAFE_DEL

def safe_join(root, rel):
    if not isinstance(rel, str):
        return None
    rel = rel.replace("\\", "/").lstrip("/")
    parts = rel.split("/")
    if not rel or ":" in rel or any(p in ("", ".", "..") for p in parts):
        return None
    real_root = os.path.realpath(root)
    full = os.path.realpath(os.path.join(real_root, *parts))
    r = os.path.normcase(real_root)
    if not os.path.normcase(full).startswith(r + os.sep):
        return None
    return full


def in_owns(path, owns):
    path = path.replace("\\", "/").lstrip("/")
    return not owns or any(path == o.rstrip("/") or path.startswith(o.rstrip("/") + "/") for o in owns)


def read_text_file(full):
    """读文本文件。返回字符串; 无法解码(二进制)返回 None。"""
    with open(full, "rb") as fh:
        data = fh.read()
    for enc in ("utf-8-sig", "gbk"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


# ---------------- 命令安全与执行 ----------------

def _unescape_cmd(s):
    """消除 cmd.exe 的 ^ 转义符（双引号外 ^X 等价于 X），防止 sh^utdown、.^. 等绕过。"""
    out, in_dq, i, n = [], False, 0, len(s)
    while i < n:
        ch = s[i]
        if ch == '"':
            in_dq = not in_dq
            out.append(ch)
            i += 1
        elif ch == "^" and not in_dq:
            if i + 1 < n:
                out.append(s[i + 1])
                i += 2
            else:
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _split_command(cmd):
    """按引号感知拆成若干段(以 & | ; 换行分隔), 每段再拆成去引号的词。
    注意: Windows cmd.exe 不识别单引号，单引号内的 & | ; > < 仍会被 cmd.exe 作为命令分隔符或重定向执行。"""
    norm = _unescape_cmd(cmd)
    segs, toks, cur, q, has = [], [], [], None, False

    def end_tok():
        nonlocal cur, has
        if has:
            toks.append("".join(cur))
        cur, has = [], False

    def end_seg():
        nonlocal toks
        end_tok()
        if toks:
            segs.append(toks)
        toks = []
    for c in norm:
        if q == '"':
            if c == '"':
                q = None
            else:
                cur.append(c)
        elif q == "'":
            if c == "'":
                q = None
            elif c in "&|;\n\r":
                # cmd.exe 下单引号不屏蔽命令连接符，立即切段检查
                q = None
                end_seg()
            elif c in "<>":
                end_tok()
            else:
                cur.append(c)
        elif c in "\"'":
            q, has = c, True
        elif c in "&|;\n\r":
            end_seg()
        elif c in "<>":
            # 拆开无空格重定向如 echo x>C:\outside\evil.bat
            end_tok()
        elif c in " \t":
            end_tok()
        else:
            cur.append(c)
            has = True
    end_seg()
    return segs


_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
_POSIX_ABS = re.compile(r"^/(etc|usr|bin|sbin|home|root|var|tmp|opt|sys|proc|dev|mnt|lib|boot|users)(/|$)", re.I)
_WIN_FLAG = re.compile(r"^/[A-Za-z]($|:)")
_FETCH = r"(curl|iwr|wget|irm|invoke-webrequest|invoke-restmethod)"
_ENV_VAR_PATH = re.compile(
    r"(%[A-Za-z_][A-Za-z0-9_]*%|![A-Za-z_][A-Za-z0-9_]*!|\$env:[A-Za-z_][A-Za-z0-9_]*|\$\{?(HOME|USERPROFILE|APPDATA|LOCALAPPDATA|TMP|TEMP|WINDIR|SYSTEMROOT)\}?)",
    re.I,
)


def _outside_cwd(tok, cwd):
    """tok 是否是工作目录外的绝对路径或环境变量展开路径。"""
    candidates = {tok, tok.split("=", 1)[-1]}
    for raw in list(candidates):
        for piece in re.split(r"[<>]+", raw):
            if piece:
                candidates.add(piece)
    for part in candidates:
        part = part.lstrip("<>").strip("\"'")
        if not part:
            continue
        if _ENV_VAR_PATH.search(part):
            return part
        expanded = os.path.expandvars(part)
        for chk in (part, expanded):
            if _DRIVE.match(chk) or chk.startswith("\\\\") or chk.startswith("//"):
                try:
                    full = os.path.normcase(os.path.realpath(chk))
                    root = os.path.normcase(os.path.realpath(cwd))
                    if full == root or full.startswith(root + os.sep):
                        continue
                except Exception:  # noqa: BLE001
                    pass
                return part
            if _POSIX_ABS.match(chk) or chk == "~" or chk.startswith("~/") or chk.startswith("~\\"):
                return part
    return None


def _check_delete(exe, args):
    ps = exe in ("remove-item", "ri")
    flagged = exe == "rimraf"
    paths = []
    for a in args:
        al = a.lower()
        if ps and al.startswith("-"):
            if al.startswith("-r") or al.startswith("-fo"):
                flagged = True
        elif al.startswith("--"):
            if al in ("--recursive", "--force"):
                flagged = True
        elif al.startswith("-") and len(al) > 1 and not ps:
            if re.search(r"[rf]", al[1:]):
                flagged = True
        elif _WIN_FLAG.match(a):
            if al[1] in "sqf":
                flagged = True
        else:
            paths.append(a)
    if not flagged:
        return None
    if not paths:
        return f"{exe} 的递归/强制删除必须明确指定路径"
    for p in paths:
        norm = p.replace("\\", "/").strip().rstrip("/")
        if norm.startswith("./"):
            norm = norm[2:]
        if norm not in SAFE_DEL:
            return f"禁止递归/强制删除 {p}(只允许删除 {', '.join(sorted(SAFE_DEL))})"
    return None


def is_dangerous(cmd, cwd, _depth=0):
    """命令不允许执行时返回原因, 允许返回 None。原因会反馈给模型。"""
    if not isinstance(cmd, str) or not cmd.strip():
        return "命令为空"
    norm_cmd = _unescape_cmd(cmd)
    low = norm_cmd.lower()
    if re.search(_FETCH + r"\b[^\n]*\|\s*(sh|bash|zsh|iex|invoke-expression|powershell|pwsh|cmd)\b", low) or \
            re.search(r"\b(iex|invoke-expression)\b.*" + _FETCH + r"\b", low) or \
            re.search(r"\b(iex|invoke-expression)\b.*downloadstring", low):
        return "禁止把网络下载的内容直接交给 shell 执行"
    for toks in _split_command(norm_cmd):
        toks = [t for t in toks if t]
        if not toks:
            continue
        exe = os.path.basename(toks[0].replace("\\", "/")).lower()
        for suf in (".exe", ".cmd", ".bat", ".com", ".ps1"):
            if exe.endswith(suf):
                exe = exe[:-len(suf)]
        args = toks[1:]
        for t in toks:
            if ".." in t.replace("\\", "/").replace("=", "/").split("/"):
                return f"禁止路径中出现 '..': {t}"
            bad = _outside_cwd(t, cwd)
            if bad:
                return f"禁止访问工作目录之外的绝对路径: {bad}"
        if exe in ("cmd", "powershell", "pwsh"):
            for a in args:
                al = a.lower()
                if exe != "cmd" and (al in ("-e", "-ec", "-enc") or al.startswith("-enc")):
                    return "禁止使用 powershell 的 -EncodedCommand"
            if _depth < 3:
                rest = None
                for k, a in enumerate(args):
                    if a.lower() in ("/c", "/k", "-c", "-command"):
                        rest = " ".join(args[k + 1:])
                        break
                if rest:
                    why = is_dangerous(rest, cwd, _depth + 1)
                    if why:
                        return why
            continue
        if exe in ("rm", "rd", "rmdir", "del", "erase", "remove-item", "ri", "rimraf"):
            why = _check_delete(exe, args)
            if why:
                return why
        elif exe == "git":
            sub = [a.lower() for a in args if not a.startswith("-")]
            opts = [a.lower() for a in args]
            if sub[:1] == ["clean"]:
                return "禁止 git clean"
            if sub[:1] == ["reset"] and "--hard" in opts:
                return "禁止 git reset --hard"
            if sub[:1] in (["checkout"], ["restore"]) and (("--" in opts and "." in opts) or sub[1:2] == ["."]):
                return "禁止 git checkout/restore . 丢弃全部改动"
        elif exe in ("format", "diskpart", "shutdown", "mkfs", "schtasks", "set-executionpolicy", "bcdedit", "cipher"):
            return f"禁止系统级命令 {exe}"
        elif exe == "reg" and args and args[0].lower() in ("add", "delete", "import"):
            return "禁止修改注册表"
        elif exe == "net" and args and args[0].lower() in ("user", "localgroup"):
            return "禁止修改系统账户"
        elif exe in ("npm", "yarn", "pnpm"):
            al = [a.lower() for a in args]
            if "-g" in al or "--global" in al or al[:1] == ["global"]:
                return f"禁止全局安装({exe} -g)，请装在项目目录里"
        elif exe in ("winget", "choco", "scoop", "apt", "apt-get", "brew") and any(a.lower() in ("install", "uninstall", "upgrade") for a in args):
            return f"禁止用 {exe} 安装系统软件"
        if any(x.lower() == "--break-system-packages" for x in args):
            return "禁止 --break-system-packages"
    return None


def _decode_out(b):
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("gbk", "replace")


def _kill_tree(p):
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=15, creationflags=0x08000000)
        else:
            os.killpg(os.getpgid(p.pid), signal.SIGKILL)
    except Exception:  # noqa: BLE001
        pass
    try:
        p.kill()
    except Exception:  # noqa: BLE001
        pass


def _scrub_env():
    """Strip sensitive API keys, tokens and credentials before spawning child shell processes."""
    clean_env = {k: v for k, v in os.environ.items()
                 if not re.search(r'(API_KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|CP_KEY|RELAY_KEY)', k, re.I)}
    clean_env["PYTHONUTF8"] = "1"
    clean_env["PYTHONIOENCODING"] = "utf-8"
    return clean_env


def _clip_output(text, head=2000, tail=6000):
    if len(text) <= head + tail + 60:
        return text
    omitted = len(text) - head - tail
    return text[:head] + f"\n... [省略中间 {omitted} 字符] ...\n" + text[-tail:]


_MAX_CMD_OUT_BYTES = 512 * 1024


def _drain_stream(stream, buf_list):
    total = 0
    try:
        while True:
            chunk = stream.read(8192)
            if not chunk:
                break
            if total < _MAX_CMD_OUT_BYTES:
                take = chunk[:_MAX_CMD_OUT_BYTES - total]
                buf_list.append(take)
                total += len(take)
    except Exception:  # noqa: BLE001
        pass
    finally:
        try:
            stream.close()
        except Exception:  # noqa: BLE001
            pass


def run_cmd(cmd, cwd, timeout=60, stop=None):
    if stop is not None and stop.is_set():
        return "[已中止: 代理停止]"
    why = is_dangerous(cmd, cwd)
    if why:
        return f"[已拒绝] {why}: {cmd}"
    env = _scrub_env()
    kw = {"shell": True, "cwd": cwd, "env": env, "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    if os.name == "nt":
        kw["creationflags"] = 0x00000200 | 0x08000000     # CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    else:
        kw["start_new_session"] = True
    try:
        p = subprocess.Popen(cmd, **kw)
    except Exception as e:  # noqa: BLE001
        return f"[执行失败] {e}"
    so_chunks, se_chunks = [], []
    t_out = threading.Thread(target=_drain_stream, args=(p.stdout, so_chunks), daemon=True)
    t_err = threading.Thread(target=_drain_stream, args=(p.stderr, se_chunks), daemon=True)
    t_out.start()
    t_err.start()
    t_end, state = time.monotonic() + timeout, ""
    try:
        while True:
            try:
                p.wait(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                if stop is not None and stop.is_set():
                    state = "[已中止: 代理停止]"
                elif time.monotonic() > t_end:
                    state = f"[超时 {timeout}s, 已终止进程树]"
                if state:
                    _kill_tree(p)
                    try:
                        p.wait(timeout=3)
                    except Exception:  # noqa: BLE001
                        pass
                    break
        t_out.join(timeout=2)
        t_err.join(timeout=2)
        out = b"".join(so_chunks) + b"".join(se_chunks)
    except Exception as e:  # noqa: BLE001
        _kill_tree(p)
        return f"[执行失败] {e}"
    clipped = _clip_output(_decode_out(out))
    if state:
        return f"{state}\n{clipped}"
    return f"exit={p.returncode}\n{clipped}"


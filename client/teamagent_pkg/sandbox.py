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


ENV_ALLOW = {"PATH", "PATHEXT", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TERM", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR",
             "COMSPEC", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "TMP", "TEMP", "VIRTUAL_ENV", "NODE_PATH"}
ENV_ALLOW_PREFIX = ("TEAM_", "PYTHON", "PIP_", "NPM_CONFIG_")
_SENSITIVE = re.compile(r"(KEY|TOKEN|SECRET|PASS|PWD|CREDENTIAL|AUTH|PAT|COOKIE|SESSION)", re.I)
CMD_ALLOW = {"git", "python", "python3", "py", "node", "npm", "npx", "pnpm", "yarn", "pytest", "pip", "uv", "ruff",
             "mypy", "tsc", "eslint", "vite", "echo", "ls", "dir", "cat", "type", "mkdir", "go", "cargo", "java",
             "javac", "mvn", "gradle", "make", "cmake", "dotnet", "deno", "bun", "rm", "del"}
_SAFE_HOME = None


def _isolated_home():
    """子进程使用的独立 HOME/APPDATA，读不到 teamctl 的 ~/.teamhub 凭据。"""
    global _SAFE_HOME
    if not _SAFE_HOME or not os.path.isdir(_SAFE_HOME):
        import tempfile
        _SAFE_HOME = tempfile.mkdtemp(prefix="teamagent-home-")
    return _SAFE_HOME


def _scrub_env():
    """环境变量白名单透传；名字像凭据的一律去掉；HOME 类变量指向隔离目录。"""
    clean_env = {}
    for k, v in os.environ.items():
        ku = k.upper()
        if _SENSITIVE.search(ku):
            continue
        if ku in ENV_ALLOW or ku.startswith(ENV_ALLOW_PREFIX):
            clean_env[k] = v
    home = _isolated_home()
    for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME"):
        clean_env[k] = home
    clean_env["PYTHONUTF8"] = "1"
    clean_env["PYTHONIOENCODING"] = "utf-8"
    return clean_env


def _allowed_cmds():
    try:
        extra = teamctl.load_cfg().get("sandbox_allow") or []
    except Exception:  # noqa: BLE001
        extra = []
    return CMD_ALLOW | {str(x).lower() for x in extra}


def _inline_code_risk(exe, args, cwd):
    """python -c / node -e 的代码也做路径检查。"""
    flags = {"python": ("-c",), "python3": ("-c",), "py": ("-c",), "node": ("-e", "--eval", "-p")}.get(exe)
    if not flags:
        return None
    for i, a in enumerate(args):
        if a in flags and i + 1 < len(args):
            code = args[i + 1]
            if re.search(r"(\.\.[\\/]|~[\\/]|expanduser|environ\[.?(HOME|USERPROFILE|APPDATA)|process\.env\.(HOME|USERPROFILE|APPDATA))", code, re.I):
                return "内联代码不能访问工作目录之外的路径"
            for lit in re.findall(r"['\"]([^'\"]+)['\"]", code):
                if _outside_cwd(lit, cwd):
                    return f"内联代码不能访问工作目录之外的路径: {lit}"
    return None


def _mask_quoted(cmd):
    """把引号内的字符替换成占位符，只留下引号外的 shell 语法用于检查。"""
    out, q = [], None
    for c in cmd:
        if q:
            out.append(c if c == q else "_")
            if c == q:
                q = None
        elif c in "\"'":
            q = c
            out.append(c)
        else:
            out.append(c)
    return "".join(out)


def parse_argv(cmd, cwd):
    """拆成 argv。返回 (argv, redirect, mode, error)。只支持单条命令 + 可选的 > / >> 工作目录内文件。"""
    masked = _mask_quoted(cmd)   # 引号内的 ; > | 是参数内容，不是 shell 语法
    if re.search(r"[|&;`\n\r]|\$\(", masked):
        return None, None, None, "不支持管道、命令连接或子命令，请拆成多条命令分别执行"
    redirect, mode = None, None
    i = masked.find(">")
    if i >= 0:
        j = i + 2 if masked[i:i + 2] == ">>" else i + 1
        target = cmd[j:].strip().strip("\"'")
        if not target or re.search(r"[<>]", masked[j:]):
            return None, None, None, "只支持一个输出重定向到工作目录内的文件"
        mode = "a" if j - i == 2 else "w"
        redirect = safe_join(cwd, target)
        if not redirect:
            return None, None, None, f"重定向目标必须在工作目录内: {target}"
        cmd, masked = cmd[:i], masked[:i]
    if "<" in masked:
        return None, None, None, "只支持一个输出重定向到工作目录内的文件"
    try:
        argv = shlex.split(cmd, posix=(os.name != "nt"))
    except ValueError as e:
        return None, None, None, f"命令解析失败: {e}"
    if os.name == "nt":
        argv = [a[1:-1] if len(a) >= 2 and a[0] == a[-1] and a[0] in "\"'" else a for a in argv]
    if not argv:
        return None, None, None, "命令为空"
    return argv, redirect, mode, None


def isolation_status():
    """界面展示用：有 Docker 走容器隔离，否则明确提示未隔离。"""
    try:
        from .sandbox_docker import docker_available
        if docker_available():
            return {"isolated": True, "label": "已隔离（Docker，只挂载工作目录）"}
    except Exception:  # noqa: BLE001
        pass
    return {"isolated": False, "label": "未隔离：本机未检测到 Docker，命令直接在本机执行"}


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


_PLUGIN_EXTRA_ENV = frozenset({"TEAMAGENT_PLUGIN_ARG", "TEAMAGENT_WORKDIR"})


def run_cmd(cmd, cwd, timeout=60, stop=None, extra_env=None):
    if stop is not None and stop.is_set():
        return "[已中止: 代理停止]"
    why = is_dangerous(cmd, cwd)
    if why:
        return f"[已拒绝] {why}: {cmd}"
    argv, redirect, mode, err = parse_argv(cmd, cwd)
    if err:
        return f"[已拒绝] {err}: {cmd}"
    exe = os.path.basename(argv[0].replace("\\", "/")).lower()
    for suf in (".exe", ".cmd", ".bat"):
        if exe.endswith(suf):
            exe = exe[:-len(suf)]
    if exe not in _allowed_cmds():
        return f"[需要确认] 命令 {exe} 不在白名单内，请用户确认后加入 sandbox_allow: {cmd}"
    why = _inline_code_risk(exe, argv[1:], cwd)
    if why:
        return f"[已拒绝] {why}: {cmd}"
    if exe in ("echo", "type", "dir", "del") and os.name == "nt":
        argv = ["cmd", "/d", "/c"] + argv   # 内建命令；argv 已校验，无连接符
    import shutil as _sh
    if exe in ("python", "python3", "py"):
        argv[0] = sys.executable   # 不走 Windows Python 安装管理器别名（隔离 LOCALAPPDATA 后会触发自动安装）
    else:
        resolved = _sh.which(argv[0])
        if resolved:
            argv[0] = resolved
    env = _scrub_env()
    if extra_env:
        for k, v in extra_env.items():
            if k in _PLUGIN_EXTRA_ENV:
                env[k] = str(v)
    try:
        import site
        env.setdefault("PYTHONUSERBASE", site.getuserbase())   # 只指向用户包目录，不含 ~/.teamhub 凭据
    except Exception:  # noqa: BLE001
        pass
    out_fh = open(redirect, mode + "b") if redirect else None
    kw = {"shell": False, "cwd": cwd, "env": env, "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    if os.name == "nt":
        kw["creationflags"] = 0x00000200 | 0x08000000     # CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    else:
        kw["start_new_session"] = True
    try:
        p = subprocess.Popen(argv, **kw)
    except Exception as e:  # noqa: BLE001
        if out_fh is not None:
            out_fh.close()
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
        if out_fh is not None:
            out_fh.write(b"".join(so_chunks))
            out = b"".join(se_chunks)
    except Exception as e:  # noqa: BLE001
        _kill_tree(p)
        return f"[执行失败] {e}"
    finally:
        if out_fh is not None:
            out_fh.close()
    clipped = _clip_output(_decode_out(out))
    if state:
        return f"{state}\n{clipped}"
    return f"exit={p.returncode}\n{clipped}"


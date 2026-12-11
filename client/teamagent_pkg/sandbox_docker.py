"""Direction 3 & 2.9.0: Local isolated sandbox execution with dedicated output dir, limits & explicit host opt-in."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time

DEFAULT_SANDBOX_IMAGE = "python:3.12-slim"
_SAFE_IMAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")


def docker_available():
    """Return True if docker CLI is installed and reachable."""
    return bool(shutil.which("docker"))


def build_docker_cmd(cmd, cwd, *, image=DEFAULT_SANDBOX_IMAGE, network="none", cpus="2", memory="2g", output_dir=None):
    """Build a hardened docker run command mounting workspace (ro when output_dir is used) and optional dedicated output dir."""
    if not _SAFE_IMAGE.fullmatch(str(image or "")):
        raise ValueError(f"不安全的沙箱镜像名: {image}")
    if network not in ("none", "bridge"):
        raise ValueError("沙箱网络模式只允许 none 或 bridge")
    real_cwd = os.path.realpath(cwd)
    if not os.path.isdir(real_cwd):
        raise ValueError("沙箱工作目录不存在")
    argv = [
        "docker", "run", "--rm",
        "--network", network,
        "--cpus", str(cpus),
        "--memory", str(memory),
        "--pids-limit", "128",
        "--read-only",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=256m",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
    ]
    if output_dir:
        real_out = os.path.realpath(output_dir)
        os.makedirs(real_out, exist_ok=True)
        argv += [
            "-v", f"{real_cwd}:/workspace:ro",
            "-v", f"{real_out}:/output:rw",
            "-e", "TEAMAGENT_OUTPUT_DIR=/output",
        ]
    else:
        argv += ["-v", f"{real_cwd}:/workspace:rw"]
    argv += ["-w", "/workspace", image, "sh", "-c", cmd]
    return argv


def collect_output_artifacts(output_dir, max_output_bytes=5 * 1024 * 1024):
    """Collect files written into the dedicated output directory with SHA-256 digests and size limits.

    Never follows symlinks inside output_dir so untrusted container code cannot exfiltrate host files.
    """
    root = Path(output_dir)
    if not root.is_dir():
        return [], {}, None
    root_resolved = root.resolve()
    items = []
    digests = {}
    total = 0
    o_nofollow = getattr(os, "O_NOFOLLOW", 0)
    o_binary = getattr(os, "O_BINARY", 0)
    for dirpath, dirnames, filenames in os.walk(root_resolved, followlinks=False):
        cur = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if not (cur / d).is_symlink())
        for fname in sorted(filenames):
            fp = cur / fname
            if fp.is_symlink():
                continue
            try:
                resolved = fp.resolve(strict=True)
            except OSError:
                continue
            if not resolved.is_relative_to(root_resolved) or not resolved.is_file():
                continue
            rel = resolved.relative_to(root_resolved).as_posix()
            try:
                fd = os.open(str(fp), os.O_RDONLY | o_nofollow | o_binary)
                with os.fdopen(fd, "rb") as fh:
                    data = fh.read()
            except OSError:
                continue
            total += len(data)
            if total > max_output_bytes:
                return [], {}, f"输出总大小超过上限 ({max_output_bytes} 字节)"
            sha = hashlib.sha256(data).hexdigest()
            digests[rel] = sha
            items.append({"path": rel, "content": data, "sha256": sha, "size": len(data)})
    return items, digests, None


def execute_runner_job(
    cmd, workspace_dir, output_dir, *,
    mode="isolated", image=DEFAULT_SANDBOX_IMAGE, network="none",
    cpus="1", memory="512m", timeout=60, max_output_bytes=5 * 1024 * 1024,
    stop_event=None, docker_check=None,
):
    """Execute a verification/compute command into a dedicated output dir with strict mode & resource limits.

    In 'isolated' mode, NEVER silently falls back to host execution when Docker is unavailable.
    Host execution requires explicit mode='host'.
    """
    os.makedirs(output_dir, exist_ok=True)
    if mode not in ("isolated", "host"):
        return {"ok": False, "state": "failed", "exit_code": -1, "error": f"不支持的执行模式: {mode}", "next_step": "请选择 isolated 或显式 host 模式"}

    if mode == "isolated":
        avail = docker_check() if callable(docker_check) else docker_available()
        if not avail:
            return {
                "ok": False,
                "state": "isolation_unavailable",
                "exit_code": -1,
                "error": "本地隔离环境（Docker）不可用，已阻止隐式降级到宿主机执行",
                "next_step": "请启动 Docker 后重试，或在确认安全边界后显式选择宿主机执行模式",
                "recovery_options": ["start_docker_and_retry", "explicit_host_mode"],
            }
        argv = build_docker_cmd(cmd, workspace_dir, image=image, network=network, cpus=cpus, memory=memory, output_dir=output_dir)
        shell = False
        run_env = None
    else:
        argv = cmd
        shell = True
        run_env = dict(os.environ, TEAMAGENT_OUTPUT_DIR=str(os.path.realpath(output_dir)), PYTHONUTF8="1")

    t0 = time.monotonic()
    try:
        proc = subprocess.Popen(
            argv, cwd=workspace_dir, env=run_env, shell=shell,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
        )
    except OSError as exc:
        return {"ok": False, "state": "failed", "exit_code": -1, "error": f"启动执行失败: {exc}", "next_step": "请检查命令与运行环境"}

    while proc.poll() is None:
        if stop_event is not None and stop_event.is_set():
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            return {
                "ok": False, "state": "stopped", "exit_code": -15,
                "error": "任务已被人工停止", "next_step": "可检查已有输出或重新领取执行",
                "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
            }
        if time.monotonic() - t0 > float(timeout):
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            return {
                "ok": False, "state": "timed_out", "exit_code": -9,
                "error": f"执行超过时间限额 ({timeout}s)，已终止进程",
                "next_step": "请缩小任务规模或适当调整时间限额后重试",
                "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
            }
        time.sleep(0.05)

    stdout, stderr = proc.communicate()
    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
    items, digests, lim_err = collect_output_artifacts(output_dir, max_output_bytes=max_output_bytes)
    if lim_err:
        return {
            "ok": False, "state": "limit_exceeded", "exit_code": proc.returncode,
            "error": lim_err, "next_step": "请清理多余输出文件或调整输出上限后重试",
            "elapsed_ms": elapsed_ms, "stdout": (stdout or "")[:2000], "stderr": (stderr or "")[:2000],
        }
    return {
        "ok": proc.returncode == 0,
        "state": "completed" if proc.returncode == 0 else "failed",
        "exit_code": proc.returncode,
        "artifacts": items,
        "artifact_digests": digests,
        "elapsed_ms": elapsed_ms,
        "stdout": (stdout or "")[:4000],
        "stderr": (stderr or "")[:4000],
        "error": "" if proc.returncode == 0 else f"命令退出码 {proc.returncode}",
        "next_step": "" if proc.returncode == 0 else "请查看输出日志修复问题后重试",
    }


# ---------------------------------------------------------------- 3.4.0 受管执行
# 受管 Runner 使用具名容器：Hub 下发 cancel 指令后按容器名 docker kill/stop，以容器真实退出码与
# 计量数据回报。隔离不可用、网络策略无法满足时一律拒绝执行，绝不回落到宿主机或开放网络。
_SAFE_NAME = re.compile(r"^ta-job-[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")
_SAFE_NET = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_OPEN_NETWORKS = {"bridge", "host", "none-open", "default"}
_NO_EGRESS_POLICIES = {"", "none", "egress-restricted", "deny", "offline"}
_PROXY_POLICIES = {"whitelist-proxy", "whitelist_proxy", "allowlist-proxy"}
_TAIL = 4000


def docker_cli(docker_bin=None):
    """docker 命令前缀。可由参数或环境变量 TEAMAGENT_DOCKER_BIN 指定可执行文件（便于宿主机固定路径）。"""
    if docker_bin:
        return list(docker_bin) if isinstance(docker_bin, (list, tuple)) else [str(docker_bin)]
    env = os.environ.get("TEAMAGENT_DOCKER_BIN", "").strip()
    return [env] if env else ["docker"]


def container_name(job_id, claim_token):
    """由作业 ID 与租约令牌摘要生成稳定容器名：宿主机重启后无需本地记忆也能定位遗留容器。"""
    tail = hashlib.sha256(str(claim_token).encode("utf-8")).hexdigest()[:10]
    return f"ta-job-{int(job_id)}-{tail}"


def _docker(args, docker_bin=None, timeout=15):
    try:
        p = subprocess.run(docker_cli(docker_bin) + list(args), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return p.returncode, (p.stdout or ""), (p.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "", "docker 命令超时"
    except OSError as exc:
        return 127, "", f"无法执行 docker: {exc}"


def docker_probe(docker_bin=None, timeout=6):
    """探测 Docker 守护进程是否真实可用（只有 CLI 存在不算可用）。"""
    rc, out, err = _docker(["version", "--format", "{{.Server.Version}}"], docker_bin, timeout)
    return {"ok": rc == 0 and bool(out.strip()), "version": out.strip(), "error": "" if rc == 0 else (err.strip()[:200] or f"rc={rc}")}


def resolve_network(policy, *, local_only=False, proxy_url="", proxy_network=""):
    """把 Hub 下发的网络策略映射为 docker 网络参数。默认 none；白名单代理必须由宿主机运维预先建好网络与代理。"""
    p = str(policy or "").strip().lower()
    if local_only or p in _NO_EGRESS_POLICIES:
        return {"ok": True, "network": "none", "env": {}, "applied": "none"}
    if p in _PROXY_POLICIES:
        net = str(proxy_network or "").strip()
        url = str(proxy_url or "").strip()
        from urllib.parse import urlsplit
        parts = urlsplit(url)
        if (not _SAFE_NET.fullmatch(net) or net.lower() in _OPEN_NETWORKS
                or parts.scheme not in ("http", "https") or not parts.hostname):
            return {"ok": False, "reason_code": "network_policy_unavailable",
                    "error": "作业要求白名单代理出口，但本节点未配置有效的代理地址与专用 Docker 网络"}
        env = {"HTTP_PROXY": url, "HTTPS_PROXY": url, "http_proxy": url, "https_proxy": url,
               "NO_PROXY": "localhost,127.0.0.1", "no_proxy": "localhost,127.0.0.1"}
        return {"ok": True, "network": net, "env": env, "applied": "whitelist-proxy"}
    return {"ok": False, "reason_code": "network_policy_unsupported",
            "error": f"不支持的网络策略 {policy!r}：受管执行只允许 none 与 whitelist-proxy"}


def build_managed_cmd(cmd, workspace_dir, output_dir, *, name, image=DEFAULT_SANDBOX_IMAGE, network="none",
                      env=None, cpus="1", memory_mb=512, pids=128, docker_bin=None):
    """受管容器命令：具名、工作区只读、输出目录读写、硬 CPU/内存(含禁用 swap)/进程数限制、无特权。"""
    if not _SAFE_NAME.fullmatch(str(name or "")):
        raise ValueError(f"不安全的容器名: {name}")
    if not _SAFE_IMAGE.fullmatch(str(image or "")):
        raise ValueError(f"不安全的沙箱镜像名: {image}")
    if network != "none" and (not _SAFE_NET.fullmatch(str(network)) or str(network).lower() in _OPEN_NETWORKS):
        raise ValueError("受管执行的网络只允许 none 或专用白名单代理网络")
    real_ws = os.path.realpath(workspace_dir)
    if not os.path.isdir(real_ws):
        raise ValueError("沙箱工作目录不存在")
    real_out = os.path.realpath(output_dir)
    os.makedirs(real_out, exist_ok=True)
    mem = max(64, min(8192, int(memory_mb)))
    cpu = max(0.1, min(16.0, float(cpus)))
    argv = docker_cli(docker_bin) + [
        "run", "--name", name, "--network", str(network),
        "--cpus", f"{cpu:g}", "--memory", f"{mem}m", "--memory-swap", f"{mem}m",
        "--pids-limit", str(int(pids)), "--read-only",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=256m",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--label", "teamagent.managed=1",
        "-v", f"{real_ws}:/workspace:ro", "-v", f"{real_out}:/output:rw",
        "-e", "TEAMAGENT_OUTPUT_DIR=/output",
    ]
    for k, v in sorted((env or {}).items()):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", k):
            raise ValueError(f"非法环境变量名: {k}")
        argv += ["-e", f"{k}={v}"]
    argv += ["-w", "/workspace", image, "sh", "-c", cmd]
    return argv


def container_state(name, docker_bin=None):
    """读取容器真实状态；容器不存在返回 None。"""
    rc, out, _ = _docker(["inspect", "--type", "container", name], docker_bin)
    if rc != 0:
        return None
    try:
        info = json.loads(out)[0]
    except (ValueError, IndexError, TypeError):
        return None
    st = info.get("State") or {}
    return {"running": bool(st.get("Running")), "exit_code": st.get("ExitCode"), "oom_killed": bool(st.get("OOMKilled")),
            "started_at": st.get("StartedAt"), "finished_at": st.get("FinishedAt"), "status": st.get("Status")}


def kill_container(name, docker_bin=None, grace=3):
    """终止容器：先 docker kill，失败则 docker stop；最终以 inspect 确认不再运行才返回 True。"""
    if not _SAFE_NAME.fullmatch(str(name or "")):
        return False
    _docker(["kill", name], docker_bin)
    st = container_state(name, docker_bin)
    if st and st["running"]:
        _docker(["stop", "-t", str(int(grace)), name], docker_bin, timeout=grace + 10)
        st = container_state(name, docker_bin)
    return st is None or not st["running"]


def remove_container(name, docker_bin=None):
    if _SAFE_NAME.fullmatch(str(name or "")):
        _docker(["rm", "-f", name], docker_bin)
    st = container_state(name, docker_bin)
    return st is None


def _parse_ts(s):
    from datetime import datetime, timezone
    try:
        s = str(s or "").strip()
        if not s or s.startswith("0001-"):
            return None
        s = s.replace("Z", "+00:00")
        m = re.match(r"^(.*\.\d{1,6})\d*(\+.*)$", s)
        if m:
            s = m.group(1) + m.group(2)
        return datetime.fromisoformat(s).astimezone(timezone.utc).timestamp()
    except ValueError:
        return None


_MEM_UNITS = {"b": 1, "kb": 1e3, "kib": 1024, "mb": 1e6, "mib": 1024 ** 2, "gb": 1e9, "gib": 1024 ** 3}


def _mem_mb(text):
    m = re.match(r"^\s*([\d.]+)\s*([A-Za-z]+)", str(text or ""))
    if not m:
        return None
    unit = _MEM_UNITS.get(m.group(2).lower())
    return None if unit is None else float(m.group(1)) * unit / (1024 ** 2)


class StatsSampler(threading.Thread):
    """周期采样 docker stats：累计 CPU 秒（CPU% × 采样间隔积分）并记录内存峰值。

    采样法对短于采样间隔的作业会低估，回传时标记 cpu_method=docker_stats_sampled；管理员可按单价计量，
    服务端以墙钟时间为计费上限。
    """

    def __init__(self, name, docker_bin=None, interval=1.0):
        super().__init__(daemon=True)
        self.name_, self.docker_bin, self.interval = name, docker_bin, interval
        self.cpu_seconds, self.peak_mb, self.samples = 0.0, None, 0
        self._stop_evt = threading.Event()

    def stop(self):
        self._stop_evt.set()

    def run(self):
        last = time.monotonic()
        while not self._stop_evt.is_set():
            rc, out, _ = _docker(["stats", "--no-stream", "--format", "{{json .}}", self.name_], self.docker_bin, timeout=8)
            now = time.monotonic()
            if rc == 0 and out.strip():
                try:
                    row = json.loads(out.strip().splitlines()[0])
                    pct = float(str(row.get("CPUPerc", "0")).strip().rstrip("%") or 0)
                    mem = _mem_mb(str(row.get("MemUsage", "")).split("/")[0])
                    self.cpu_seconds += max(0.0, pct) / 100.0 * (now - last)
                    if mem is not None:
                        self.peak_mb = mem if self.peak_mb is None else max(self.peak_mb, mem)
                    self.samples += 1
                except (ValueError, TypeError):
                    pass
            last = now
            self._stop_evt.wait(self.interval)


def _drain(stream, sink):
    try:
        for chunk in iter(lambda: stream.read(1024), ""):
            sink.append(chunk)
            if sum(len(x) for x in sink) > _TAIL * 4:
                del sink[:len(sink) // 2]
    except (OSError, ValueError):
        pass


def run_managed_container(
    cmd, workspace_dir, output_dir, *, name, image=DEFAULT_SANDBOX_IMAGE, network_policy="none", local_only=False,
    proxy_url="", proxy_network="", cpus="1", memory_mb=512, timeout=60, max_output_bytes=5 * 1024 * 1024,
    stop_event=None, on_started=None, docker_bin=None, sample_interval=1.0,
):
    """在具名容器中执行作业并返回真实退出码、计量数据与成果校验值。

    stop_event 置位 -> docker kill/stop 容器并返回 cancelled=True（退出码取容器真实值）。
    """
    os.makedirs(output_dir, exist_ok=True)
    base = {"container_name": name, "cancelled": False, "applied_network": "none"}
    probe = docker_probe(docker_bin)
    if not probe["ok"]:
        return dict(base, ok=False, state="isolation_unavailable", exit_code=-1,
                    error=f"Docker 守护进程不可用，已阻止降级到宿主机执行: {probe['error']}",
                    next_step="请启动 Docker 后重新领取，或由成员显式选择宿主机模式")
    net = resolve_network(network_policy, local_only=local_only, proxy_url=proxy_url, proxy_network=proxy_network)
    if not net["ok"]:
        return dict(base, ok=False, state="isolation_unavailable", exit_code=-1, error=net["error"],
                    reason_code=net["reason_code"], next_step="请调整节点网络配置或作业网络策略")
    try:
        argv = build_managed_cmd(cmd, workspace_dir, output_dir, name=name, image=image, network=net["network"], env=net["env"],
                                 cpus=cpus, memory_mb=memory_mb, docker_bin=docker_bin)
    except ValueError as exc:
        return dict(base, ok=False, state="failed", exit_code=-1, error=str(exc), next_step="请检查作业参数")
    remove_container(name, docker_bin)  # 清理同名遗留容器
    base["applied_network"] = net["applied"]

    t0 = time.monotonic()
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    except OSError as exc:
        return dict(base, ok=False, state="failed", exit_code=-1, error=f"启动容器失败: {exc}", next_step="请检查 Docker 安装")
    out_buf, err_buf = [], []
    readers = [threading.Thread(target=_drain, args=(proc.stdout, out_buf), daemon=True),
               threading.Thread(target=_drain, args=(proc.stderr, err_buf), daemon=True)]
    for r in readers:
        r.start()
    sampler = StatsSampler(name, docker_bin, sample_interval)
    sampler.start()

    started_called = False
    cancelled = timed_out = False
    try:
        while proc.poll() is None:
            if not started_called:
                st = container_state(name, docker_bin)
                if st and st["running"]:
                    started_called = True
                    if on_started:
                        on_started(name)
                elif time.monotonic() - t0 > 20:
                    started_called = True  # 容器迟迟未进入运行态：交由退出处理
            if stop_event is not None and stop_event.is_set():
                cancelled = True
                kill_container(name, docker_bin)
                break
            if time.monotonic() - t0 > float(timeout):
                timed_out = True
                kill_container(name, docker_bin)
                break
            time.sleep(0.05)
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
        if not started_called and on_started and not cancelled and not timed_out:
            on_started(name)  # 极短作业：启动即结束，仍需先确认启动再回报
    finally:
        sampler.stop()
        for r in readers:
            r.join(timeout=3)
    sampler.join(timeout=3)

    st = container_state(name, docker_bin) or {}
    exit_code = st.get("exit_code") if isinstance(st.get("exit_code"), int) else proc.returncode
    s_ts, f_ts = _parse_ts(st.get("started_at")), _parse_ts(st.get("finished_at"))
    wall_ms = round((f_ts - s_ts) * 1000.0, 2) if (s_ts and f_ts and f_ts >= s_ts) else round((time.monotonic() - t0) * 1000.0, 2)
    metrics = {"wall_ms": wall_ms, "cpu_seconds": round(sampler.cpu_seconds, 3) if sampler.samples else None,
               "peak_memory_mb": round(sampler.peak_mb, 2) if sampler.peak_mb is not None else None,
               "cpu_method": "docker_stats_sampled", "samples": sampler.samples}
    oom = bool(st.get("oom_killed"))
    remove_container(name, docker_bin)
    stdout, stderr = "".join(out_buf)[-_TAIL:], "".join(err_buf)[-_TAIL:]
    res = dict(base, exit_code=exit_code, metrics=metrics, stdout=stdout, stderr=stderr, cancelled=cancelled)
    if cancelled:
        return dict(res, ok=False, state="cancelled_confirmed", error="已按 Hub 指令终止容器", next_step="可重新领取执行")
    if timed_out:
        return dict(res, ok=False, state="timed_out", error=f"执行超过时间限额 ({timeout}s)，已终止容器",
                    next_step="请缩小任务规模或调整时间限额后重试")
    if oom:
        return dict(res, ok=False, state="limit_exceeded", error=f"容器内存超过硬限额 {memory_mb} MB 被终止",
                    next_step="请调大内存上限或优化任务")
    items, digests, lim_err = collect_output_artifacts(output_dir, max_output_bytes=max_output_bytes)
    if lim_err:
        return dict(res, ok=False, state="limit_exceeded", error=lim_err, next_step="请清理多余输出文件或调整输出上限后重试")
    good = exit_code == 0
    return dict(res, ok=good, state="completed" if good else "failed", artifacts=items, artifact_digests=digests,
                error="" if good else f"容器退出码 {exit_code}", next_step="" if good else "请查看输出日志修复问题后重试")


def run_in_docker(cmd, cwd, timeout=120, *, image=DEFAULT_SANDBOX_IMAGE, network="none"):
    """Execute a command inside an isolated Docker sandbox container."""
    if not docker_available():
        return "exit=-1\n[docker-sandbox] 未检测到 Docker，请安装 Docker Desktop/Engine 或切换为宿主机模式"
    argv = build_docker_cmd(cmd, cwd, image=image, network=network)
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        out = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        return f"exit={proc.returncode}\n{out.strip()}"
    except subprocess.TimeoutExpired:
        return f"exit=-1\n[docker-sandbox] 命令超时 ({timeout}s)"
    except OSError as exc:
        return f"exit=-1\n[docker-sandbox] 启动失败: {exc}"

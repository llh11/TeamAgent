"""Direction 3: Optional Docker / DevContainer isolated sandbox for local command execution."""
import os
import re
import shutil
import subprocess

DEFAULT_SANDBOX_IMAGE = "python:3.12-slim"
_SAFE_IMAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")


def docker_available():
    """Return True if docker CLI is installed and reachable."""
    return bool(shutil.which("docker"))


def build_docker_cmd(cmd, cwd, *, image=DEFAULT_SANDBOX_IMAGE, network="none", cpus="2", memory="2g"):
    """Build a hardened docker run command mounting only the resolved workspace directory."""
    if not _SAFE_IMAGE.fullmatch(str(image or "")):
        raise ValueError(f"不安全的沙箱镜像名: {image}")
    if network not in ("none", "bridge"):
        raise ValueError("沙箱网络模式只允许 none 或 bridge")
    real_cwd = os.path.realpath(cwd)
    if not os.path.isdir(real_cwd):
        raise ValueError("沙箱工作目录不存在")
    return [
        "docker", "run", "--rm",
        "--network", network,
        "--cpus", str(cpus),
        "--memory", str(memory),
        "--pids-limit", "128",
        "--read-only",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=256m",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "-v", f"{real_cwd}:/workspace:rw",
        "-w", "/workspace",
        image,
        "sh", "-c", cmd,
    ]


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

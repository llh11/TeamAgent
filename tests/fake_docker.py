"""tests 夹具：仿 docker CLI（只替代 docker 二进制本身）。

命令构造、控制流、状态回报都由真实的 sandbox_docker / runner_daemon 代码完成；本脚本只负责
“接收 docker 参数 → 在宿主机进程里执行作业命令 → 记录容器状态”。它不做真正的镜像隔离、
内存/CPU 硬限制、只读挂载与网络阻断，这些必须在目标宿主机用真实 Docker 验收。
stats 输出为固定夹具值，只用于验证采样与回报链路，不代表真实计量。
状态目录由环境变量 FAKE_DOCKER_STATE 指定；FAKE_DOCKER_DOWN=1 模拟守护进程不可用。
"""
import json
import os
import subprocess
import sys
import time

STATE = os.environ.get("FAKE_DOCKER_STATE", "")
VALUE_OPTS = {"--name", "--network", "--cpus", "--memory", "--memory-swap", "--pids-limit", "--tmpfs",
              "--cap-drop", "--security-opt", "--label", "-v", "-e", "-w", "--format", "-t", "--type"}


def _path(name, ext="json"):
    return os.path.join(STATE, f"{name}.{ext}")


def _load(name):
    try:
        with open(_path(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _save(name, data):
    tmp = _path(name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, _path(name))


def _kill_pid(pid):
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def _iso(ts):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def cmd_run(args):
    name, mounts, env, cmd, i = "", {}, dict(os.environ), "", 0
    while i < len(args):
        tok = args[i]
        if tok in VALUE_OPTS:
            val = args[i + 1]
            if tok == "--name":
                name = val
            elif tok == "-v":
                host, cpath, _mode = val.rsplit(":", 2)
                mounts[cpath] = host
            elif tok == "-e":
                k, _, v = val.partition("=")
                env[k] = v
            i += 2
        elif tok.startswith("-"):
            i += 1
        else:
            cmd = args[i + 3] if len(args) > i + 3 and args[i + 1] == "sh" and args[i + 2] == "-c" else ""
            break
    if not name or not cmd:
        print("fake-docker: 无法解析 run 参数", file=sys.stderr)
        return 125
    # 记录实际收到的隔离参数，供测试断言命令构造（真实隔离效果需目标宿主机验收）
    _save(name + ".argv", args)
    for stale in (_path(name, "killed"),):
        if os.path.exists(stale):
            os.remove(stale)
    env["TEAMAGENT_OUTPUT_DIR"] = mounts.get("/output", "")
    proc = subprocess.Popen(cmd, shell=True, cwd=mounts.get("/workspace") or None, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    started = time.time()
    _save(name, {"running": True, "pid": proc.pid, "started": started, "exit_code": None})
    out, err = proc.communicate()
    killed = os.path.exists(_path(name, "killed"))
    code = 137 if killed else proc.returncode
    _save(name, {"running": False, "pid": proc.pid, "started": started, "finished": time.time(), "exit_code": code})
    sys.stdout.write(out or "")
    sys.stderr.write(err or "")
    return code


def cmd_inspect(args):
    name = args[-1]
    st = _load(name)
    if not st:
        print("[]")
        return 1
    state = {"Running": bool(st["running"]), "ExitCode": st["exit_code"] if st["exit_code"] is not None else 0,
             "OOMKilled": False, "Status": "running" if st["running"] else "exited",
             "StartedAt": _iso(st["started"]), "FinishedAt": _iso(st["finished"]) if st.get("finished") else "0001-01-01T00:00:00Z"}
    print(json.dumps([{"Name": name, "State": state}]))
    return 0


def cmd_kill(args):
    st = _load(args[-1])
    if not st or not st["running"]:
        return 1
    with open(_path(args[-1], "killed"), "w") as f:
        f.write("1")
    _kill_pid(st["pid"])
    return 0


def cmd_stats(args):
    st = _load(args[-1])
    if not st or not st["running"]:
        return 1
    print(json.dumps({"Name": args[-1], "CPUPerc": "25.00%", "MemUsage": "12.5MiB / 512MiB"}))
    return 0


def cmd_rm(args):
    name = args[-1]
    for ext in ("json", "killed", "argv.json"):
        p = _path(name, ext)
        if os.path.exists(p):
            os.remove(p)
    return 0


def main():
    if os.environ.get("FAKE_DOCKER_DOWN") == "1":
        print("Cannot connect to the Docker daemon", file=sys.stderr)
        return 1
    a = sys.argv[1:]
    if not a:
        return 1
    sub, rest = a[0], a[1:]
    if sub == "version":
        print("fake-24.0.0")
        return 0
    return {"run": cmd_run, "inspect": cmd_inspect, "kill": cmd_kill, "stop": cmd_kill,
            "stats": cmd_stats, "rm": cmd_rm}.get(sub, lambda _a: 1)(rest)


if __name__ == "__main__":
    sys.exit(main())

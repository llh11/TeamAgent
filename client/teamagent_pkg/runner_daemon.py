"""TeamAgent 3.4.0 受管 Runner 守护进程。

控制循环：心跳(含 Docker 真实可用性) → 拉取并执行 cancel 指令 → 领取指派给本节点的作业 → 下载冻结工作区并校验 SHA-256
→ 具名容器执行(工作区 :ro、输出 :rw、硬 CPU/内存/超时、默认 --network none) → 容器真正运行后才回报 running_confirmed
→ 监听 Hub 的 cancelling 指令并 docker kill/stop → 回报 cancelled_confirmed 或真实退出码、成果 SHA-256、CPU/内存/墙钟计量。

只使用 rn_ 节点凭证，不读取也不保存任何成员 Token。凭证来自环境变量 TEAMAGENT_NODE_KEY 或 --key-file，不接受命令行明文参数。
进行中作业会持久化到 state_dir/inflight，宿主机重启后启动即对账：有 cancel 指令则确认取消，否则回报 interrupted_recoverable。

用法：
    python -m teamagent_pkg.runner_daemon --hub https://hub.example --runner-id gpu-1 --key-file /etc/teamagent/node.key
"""
import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request

try:
    from . import sandbox_docker as sd
except ImportError:  # 允许 `python runner_daemon.py` 直接运行
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import sandbox_docker as sd  # type: ignore[no-redef]

AGENT_VERSION = "3.4.0"
_SAFE_REL = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._/\- ]{0,299}$")


class HubError(Exception):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {body}")
        self.status, self.body = status, body


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "节点凭证请求禁止跟随重定向", headers, fp)


def urllib_transport(hub_url, key, timeout=20):
    """默认 HTTP 传输：Authorization 头携带节点凭证，禁止重定向以免凭证外泄。"""
    opener = urllib.request.build_opener(_NoRedirect)
    base = hub_url.rstrip("/")

    def call(method, path, body=None):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(base + path, data=data, method=method, headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": f"teamagent-runner/{AGENT_VERSION}"})
        try:
            with opener.open(req, timeout=timeout) as r:
                return r.status, json.loads(r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read().decode("utf-8") or "{}")
            except ValueError:
                return e.code, {"ok": False, "error": str(e)}
    return call


class RunnerDaemon:
    def __init__(self, transport, runner_id, state_dir, *, docker_bin=None, max_slots=1, max_memory_mb=2048,
                 max_cpus=2.0, max_timeout_sec=600, proxy_url="", proxy_network="", sample_interval=1.0, log=None):
        self.call = transport
        self.runner_id = runner_id
        self.state_dir = os.path.abspath(state_dir)
        self.docker_bin = docker_bin
        self.max_slots = max(1, int(max_slots))
        self.caps = {"memory_mb": int(max_memory_mb), "cpus": float(max_cpus), "timeout_sec": int(max_timeout_sec)}
        self.proxy_url, self.proxy_network = proxy_url, proxy_network
        self.sample_interval = sample_interval
        self.log = log or (lambda msg: print(f"[runner {time.strftime('%H:%M:%S')}] {msg}", flush=True))
        self.running = {}          # (project_id, job_id) -> {"thread", "stop", "claim_token", "container"}
        self.lock = threading.Lock()
        self._stop_all = threading.Event()
        os.makedirs(os.path.join(self.state_dir, "inflight"), exist_ok=True)
        os.makedirs(os.path.join(self.state_dir, "work"), exist_ok=True)

    # ------------------------------------------------------------ HTTP 辅助
    def _post(self, path, body, retries=3):
        last = None
        for i in range(retries):
            try:
                return self.call("POST", path, body)
            except (OSError, urllib.error.URLError) as exc:
                last = exc
                time.sleep(min(2.0, 0.3 * (i + 1)))
        raise HubError(0, f"网络错误: {last}")

    def _get(self, path):
        return self.call("GET", path, None)

    # ------------------------------------------------------------ 本地持久状态
    def _state_path(self, pid, jid):
        return os.path.join(self.state_dir, "inflight", f"{pid}_{jid}.json")

    def _save_state(self, pid, jid, data):
        tmp = self._state_path(pid, jid) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, self._state_path(pid, jid))

    def _drop_state(self, pid, jid):
        for p in (self._state_path(pid, jid), os.path.join(self.state_dir, "work", f"{pid}-{jid}")):
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            elif os.path.exists(p):
                os.remove(p)

    # ------------------------------------------------------------ 心跳 / 指令 / 领取
    def active_slots(self):
        with self.lock:
            return len(self.running)

    def heartbeat(self):
        probe = sd.docker_probe(self.docker_bin)
        status = "busy" if self.active_slots() >= self.max_slots else "ready"
        code, body = self._post("/api/runner-node/heartbeat", {
            "status": status, "active_slots": self.active_slots(), "docker_ok": probe["ok"], "agent_version": AGENT_VERSION})
        if code != 200:
            raise HubError(code, body)
        return probe, body

    def process_directives(self):
        code, body = self._get("/api/runner-node/directives")
        if code != 200:
            raise HubError(code, body)
        handled = []
        for d in body.get("directives", []):
            if d.get("kind") != "cancel":
                continue
            key = (d["project_id"], d["job_id"])
            with self.lock:
                job = self.running.get(key)
            if job:
                job["stop"].set()      # 作业线程负责 docker kill 并回报 cancelled_confirmed
                handled.append(("signalled", d["job_id"]))
            elif d.get("job_state") == "cancelling":
                # 本机没有该作业的运行记录（如宿主机重启后）：清理遗留容器并直接确认取消
                name = d.get("container_name") or sd.container_name(d["job_id"], d.get("claim_token", ""))
                sd.kill_container(name, self.docker_bin)
                sd.remove_container(name, self.docker_bin)
                c, b = self._post(f"/api/runner-node/jobs/{d['job_id']}/confirm-cancel", {
                    "project_id": d["project_id"], "claim_token": d.get("claim_token", ""), "exit_code": -15,
                    "metrics": {}})
                if c == 200:
                    self._drop_state(d["project_id"], d["job_id"])
                    self._post(f"/api/runner-node/directives/{d['id']}/ack", {})
                handled.append(("confirmed", d["job_id"], c))
            else:
                self._post(f"/api/runner-node/directives/{d['id']}/ack", {})  # 作业已结束，指令作废
                handled.append(("obsolete", d["job_id"]))
        return handled

    def claim_next(self):
        if self.active_slots() >= self.max_slots:
            return None
        with self.lock:
            running_ids = [k[1] for k in self.running]
        code, body = self._post("/api/runner-node/jobs/claim", {"exclude": running_ids})
        if code != 200:
            raise HubError(code, body)
        job = body.get("job")
        if not job:
            return None
        key = (job["project_id"], job["id"])
        stop = threading.Event()
        rec = {"stop": stop, "claim_token": job["claim_token"], "container": sd.container_name(job["id"], job["claim_token"])}
        with self.lock:
            if key in self.running:
                return None
            self.running[key] = rec
        self._save_state(key[0], key[1], {"project_id": key[0], "job_id": key[1], "claim_token": job["claim_token"],
                                          "container": rec["container"], "task_id": job.get("task_id"), "claimed_at": time.time()})
        t = threading.Thread(target=self._execute, args=(job, rec), daemon=True, name=f"job-{job['id']}")
        rec["thread"] = t
        t.start()
        return job["id"]

    def tick(self):
        """一轮控制循环；返回摘要，异常由调用方记录后继续下一轮。"""
        probe, _ = self.heartbeat()
        handled = self.process_directives()
        claimed = self.claim_next() if probe["ok"] else None
        return {"docker_ok": probe["ok"], "directives": handled, "claimed": claimed}

    def wait_idle(self, timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            if self.active_slots() == 0:
                return True
            time.sleep(0.05)
        return False

    # ------------------------------------------------------------ 作业执行
    def _fetch_workspace(self, job, ws_dir):
        code, body = self._get(f"/api/runner-node/jobs/{job['id']}/workspace?project_id={job['project_id']}")
        if code != 200:
            raise HubError(code, body)
        os.makedirs(ws_dir, exist_ok=True)
        real = os.path.realpath(ws_dir)
        for f in body.get("files", []):
            rel = str(f.get("path") or "")
            if not _SAFE_REL.fullmatch(rel) or ".." in rel.split("/") or rel.startswith("/"):
                raise ValueError(f"工作区路径非法: {rel!r}")
            raw = base64.b64decode(f.get("content_b64") or "")
            if hashlib.sha256(raw).hexdigest() != f.get("sha256"):
                raise ValueError(f"工作区文件校验失败: {rel}")
            target = os.path.realpath(os.path.join(real, rel))
            if not target.startswith(real + os.sep):
                raise ValueError(f"工作区路径越界: {rel!r}")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as fh:
                fh.write(raw)

    def _clamp(self, limits):
        def num(v, lo, hi, default):
            try:
                return max(lo, min(hi, float(v)))
            except (TypeError, ValueError):
                return default
        return {
            "cpus": num(limits.get("cpus"), 0.1, self.caps["cpus"], 1.0),
            "memory_mb": int(num(limits.get("memory_mb"), 64, self.caps["memory_mb"], 512)),
            "timeout_sec": int(num(limits.get("timeout_sec"), 1, self.caps["timeout_sec"], 60)),
            "max_output_bytes": int(num(limits.get("max_output_bytes"), 1024, 50 * 1024 * 1024, 5 * 1024 * 1024)),
        }

    def _execute(self, job, rec):
        pid, jid, token = job["project_id"], job["id"], job["claim_token"]
        key = (pid, jid)
        work = os.path.join(self.state_dir, "work", f"{pid}-{jid}")
        ws_dir, out_dir = os.path.join(work, "ws"), os.path.join(work, "out")
        started = {"ok": False}
        try:
            try:
                shutil.rmtree(work, ignore_errors=True)
                self._fetch_workspace(job, ws_dir)
                os.makedirs(out_dir, exist_ok=True)
            except (HubError, ValueError, OSError) as exc:
                self._report_complete(job, {"ok": False, "state": "failed", "exit_code": -1, "error": f"准备工作区失败: {exc}",
                                            "metrics": {}, "applied_network": "none"}, out_dir)
                return
            lim = self._clamp(job.get("limits") or {})

            def on_started(name):
                c, b = self._post(f"/api/runner-node/jobs/{jid}/confirm-start", {
                    "project_id": pid, "claim_token": token, "container_name": name})
                started["ok"] = c == 200
                if c != 200:
                    self.log(f"作业 #{jid} 确认启动被拒绝({c})，终止容器: {b.get('error') if isinstance(b, dict) else b}")
                    rec["stop"].set()

            res = sd.run_managed_container(
                job["command"], ws_dir, out_dir, name=rec["container"], image=job.get("image") or sd.DEFAULT_SANDBOX_IMAGE,
                network_policy=job.get("network_policy") or "none", local_only=bool(job.get("local_only")),
                proxy_url=self.proxy_url, proxy_network=self.proxy_network, cpus=lim["cpus"], memory_mb=lim["memory_mb"],
                timeout=lim["timeout_sec"], max_output_bytes=lim["max_output_bytes"], stop_event=rec["stop"],
                on_started=on_started, docker_bin=self.docker_bin, sample_interval=self.sample_interval)
            if res.get("cancelled"):
                self._report_cancel(job, res)
            else:
                self._report_complete(job, res, out_dir)
        except Exception as exc:  # 守护进程不因单个作业崩溃；保留 inflight 状态以便重启对账
            self.log(f"作业 #{jid} 执行异常: {exc!r}")
        finally:
            with self.lock:
                self.running.pop(key, None)

    def _report_cancel(self, job, res):
        pid, jid = job["project_id"], job["id"]
        c, b = self._post(f"/api/runner-node/jobs/{jid}/confirm-cancel", {
            "project_id": pid, "claim_token": job["claim_token"], "exit_code": res.get("exit_code"),
            "metrics": res.get("metrics") or {}})
        if c in (200, 409, 404):
            self._drop_state(pid, jid)   # 409/404：Hub 侧作业已不处于 cancelling（已被恢复/收回），无需重复回报
        self.log(f"作业 #{jid} 取消回报 {c}")
        return c, b

    def _report_complete(self, job, res, out_dir):
        pid, jid = job["project_id"], job["id"]
        local_only = bool(job.get("local_only"))
        body = {
            "project_id": pid, "claim_token": job["claim_token"], "delivery_id": f"node-{jid}-{job['claim_token'][-10:]}",
            "state": res.get("state") or "failed", "exit_code": res.get("exit_code"), "metrics": res.get("metrics") or {},
            "artifact_digests": res.get("artifact_digests") or {}, "error": res.get("error") or "", "next_step": res.get("next_step") or "",
            "runtime": "docker", "applied_network": res.get("applied_network") or "none",
        }
        if not local_only:
            body["stdout_tail"], body["stderr_tail"] = (res.get("stdout") or "")[-2000:], (res.get("stderr") or "")[-2000:]
        # 仅真实任务作业、且非本地限定时才上传成果文件；评测作业与本地限定作业只回传校验值
        if res.get("state") == "completed" and job.get("task_id") and not local_only:
            declared = set(job.get("outputs") or [])
            files = []
            for a in res.get("artifacts") or []:
                if declared and a["path"] not in declared:
                    continue
                files.append({"path": a["path"], "sha256": a["sha256"], "content_b64": base64.b64encode(a["content"]).decode()})
            if files:
                body["files"] = files
        c, b = self._post(f"/api/runner-node/jobs/{jid}/complete", body)
        if c in (200, 409, 403, 404, 422):
            self._drop_state(pid, jid)   # 终态已被 Hub 接受或明确拒绝；拒绝原因记入日志，不无限重试
        self.log(f"作业 #{jid} 回传 {c} state={body['state']} exit={body['exit_code']}")
        return c, b

    # ------------------------------------------------------------ 启动对账（宿主机重启 / 守护进程崩溃后）
    def recover(self):
        """对账本地 inflight 记录：先清理遗留容器；Hub 有 cancel 指令则确认取消，否则回报 interrupted_recoverable。"""
        results = []
        d_code, d_body = self._get("/api/runner-node/directives")
        cancel_ids = {(x["project_id"], x["job_id"]) for x in d_body.get("directives", [])} if d_code == 200 else set()
        folder = os.path.join(self.state_dir, "inflight")
        for fn in sorted(os.listdir(folder)):
            if not fn.endswith(".json"):
                continue
            try:
                st = json.load(open(os.path.join(folder, fn), encoding="utf-8"))
            except (OSError, ValueError):
                continue
            pid, jid = st["project_id"], st["job_id"]
            with self.lock:
                if (pid, jid) in self.running:
                    continue
            sd.kill_container(st["container"], self.docker_bin)
            sd.remove_container(st["container"], self.docker_bin)
            if (pid, jid) in cancel_ids:
                c, _ = self._post(f"/api/runner-node/jobs/{jid}/confirm-cancel", {
                    "project_id": pid, "claim_token": st["claim_token"], "exit_code": -15, "metrics": {}})
                action = "confirm_cancel"
            else:
                c, _ = self._post(f"/api/runner-node/jobs/{jid}/complete", {
                    "project_id": pid, "claim_token": st["claim_token"], "state": "interrupted_recoverable", "exit_code": None,
                    "delivery_id": f"node-{jid}-recover", "error": "Runner 宿主机/守护进程重启，作业被中断",
                    "next_step": "请重新领取执行", "runtime": "docker"})
                action = "interrupted"
            if c in (200, 409, 403, 404):
                self._drop_state(pid, jid)
            results.append({"job_id": jid, "action": action, "status": c})
        return results

    def run_forever(self, poll=2.0, heartbeat_every=15.0):
        self.log(f"Runner {self.runner_id} 启动，state_dir={self.state_dir}")
        try:
            self.log(f"启动对账: {self.recover()}")
        except (HubError, OSError, urllib.error.URLError) as exc:
            self.log(f"启动对账失败，稍后重试: {exc}")
        last_hb = 0.0
        docker_ok = False
        while not self._stop_all.is_set():
            try:
                if time.time() - last_hb >= heartbeat_every:
                    probe, _ = self.heartbeat()
                    docker_ok = probe["ok"]
                    last_hb = time.time()
                self.process_directives()
                if docker_ok:   # Docker 不可用时只维持心跳，不领取新作业
                    self.claim_next()
            except (HubError, OSError, urllib.error.URLError) as exc:
                self.log(f"控制循环异常（将重试）: {exc}")
            self._stop_all.wait(poll)

    def shutdown(self):
        """优雅停止：不再领取；容器保持由 Hub 指令或超时处理，inflight 状态保留供下次启动对账。"""
        self._stop_all.set()


def _read_key(args):
    if args.key_file:
        return open(args.key_file, encoding="utf-8").read().strip()
    return os.environ.get("TEAMAGENT_NODE_KEY", "").strip()


def main(argv=None):
    p = argparse.ArgumentParser(description="TeamAgent 受管 Runner 守护进程（节点凭证）")
    p.add_argument("--hub", required=True, help="Hub 地址，如 https://hub.example")
    p.add_argument("--runner-id", required=True)
    p.add_argument("--key-file", help="节点凭证文件（或设置环境变量 TEAMAGENT_NODE_KEY）")
    p.add_argument("--state-dir", default=os.path.join(os.path.expanduser("~"), ".teamagent-runner"))
    p.add_argument("--max-slots", type=int, default=1)
    p.add_argument("--max-memory-mb", type=int, default=2048)
    p.add_argument("--max-cpus", type=float, default=2.0)
    p.add_argument("--max-timeout-sec", type=int, default=600)
    p.add_argument("--proxy-url", default="", help="白名单代理地址（作业要求 whitelist-proxy 时使用）")
    p.add_argument("--proxy-network", default="", help="连接白名单代理的专用 Docker 网络")
    p.add_argument("--poll", type=float, default=2.0)
    p.add_argument("--once", action="store_true", help="只执行一轮（对账+心跳+指令+领取）后等待作业结束并退出")
    a = p.parse_args(argv)
    key = _read_key(a)
    if not re.fullmatch(r"rn_([a-f0-9]{32}|legacy)_[a-f0-9]{32}", key):
        print("缺少有效的节点凭证：请设置 TEAMAGENT_NODE_KEY 或 --key-file（rn_ 开头）", file=sys.stderr)
        return 2
    d = RunnerDaemon(urllib_transport(a.hub, key), a.runner_id, a.state_dir, max_slots=a.max_slots,
                     max_memory_mb=a.max_memory_mb, max_cpus=a.max_cpus, max_timeout_sec=a.max_timeout_sec,
                     proxy_url=a.proxy_url, proxy_network=a.proxy_network)
    if a.once:
        d.recover()
        print(d.tick())
        d.wait_idle(a.max_timeout_sec + 30)
        return 0
    try:
        d.run_forever(poll=a.poll)
    except KeyboardInterrupt:
        d.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())

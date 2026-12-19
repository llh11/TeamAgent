"""独立作业 Worker: 从 Redis(RQ)取出长作业, 在本进程内执行(规划/论文起草/复现校验/评测/部署等)。

用法(在 hub 目录下, 与 Hub 使用同一份环境变量与存储卷):
    python job_worker.py                 # 常驻 Worker(Linux 下每个作业 fork 一个子进程, 超时可被强制终止)
    python job_worker.py --burst         # 队列清空即退出(测试/一次性消费)
    python job_worker.py --simple        # 不 fork, 同进程执行(Windows 或无 fork 环境; 用线程定时器做超时)

必需环境: TEAMAGENT_REDIS_URL、TEAMAGENT_MYSQL_*、CLOUDPIVOT_STORAGE(与 Hub 相同)。
作业存活由数据库租约(jobs.lease_until)与本进程心跳线程决定; Worker 异常退出后租约过期, Hub 会把作业标为中断。"""
import argparse
import logging
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.dirname(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

log = logging.getLogger("teamagent.worker")


def worker_class(simple=False):
    """Linux 默认 rq.Worker(fork 隔离); Windows 或 simple=True 用 SimpleWorker + 定时器式超时。"""
    from rq import SimpleWorker, Worker
    if simple or not hasattr(os, "fork"):
        from rq.timeouts import TimerDeathPenalty

        class HubSimpleWorker(SimpleWorker):
            death_penalty_class = TimerDeathPenalty

            def _install_signal_handlers(self):  # 测试/嵌入场景可能不在主线程, 此时不安装信号处理
                import threading
                if threading.current_thread() is threading.main_thread():
                    super()._install_signal_handlers()

        return HubSimpleWorker
    return Worker


def build_worker(queue_name=None, name=None, simple=False, connection=None):
    import jobs
    from rq import Queue
    from rq.serializers import JSONSerializer
    conn = connection or jobs.redis_client()
    queue = Queue(queue_name or jobs.QUEUE_NAME, connection=conn, serializer=JSONSerializer)
    return worker_class(simple)([queue], connection=conn, name=name, serializer=JSONSerializer)


def load_hub():
    """加载整个 Hub 应用, 让所有蓝图模块(planner/papers/...)可被按名导入, 并复用同一套启动校验。"""
    import app  # noqa: F401
    return app


def main(argv=None):
    ap = argparse.ArgumentParser(description="TeamAgent 作业 Worker")
    ap.add_argument("--burst", action="store_true", help="队列清空后退出")
    ap.add_argument("--simple", action="store_true", help="不 fork, 在当前进程内执行作业")
    ap.add_argument("--queue", default=None, help="队列名(默认 teamagent-jobs)")
    ap.add_argument("--name", default=None, help="Worker 名称")
    ap.add_argument("--max-idle", type=int, default=None, help="空闲多少秒后退出")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    load_hub()
    import jobs
    if not jobs.redis_url():
        log.error("未配置 TEAMAGENT_REDIS_URL, Worker 无法启动")
        return 2
    try:
        jobs.redis_client().ping()
    except Exception as exc:  # noqa: BLE001
        log.error("无法连接 Redis(%s): %s", jobs.redis_url().split("@")[-1], exc)
        return 3
    worker = build_worker(args.queue, args.name, args.simple)
    log.info("作业 Worker %s 启动: 队列=%s 模式=%s", worker.name, args.queue or jobs.QUEUE_NAME,
             "simple" if isinstance(worker, worker_class(True)) else "fork")
    worker.work(burst=args.burst, max_idle_time=args.max_idle)
    return 0


if __name__ == "__main__":
    sys.exit(main())

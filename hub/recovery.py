import accounts
"""Fast, deterministic recovery of interrupted work, independent of client polling."""
import json
import logging
import os
import re
import threading
import time

import store
import tasks as T
import timing

SCAN_SECONDS = 10
IDLE_AFTER = 600      # 这么久没有人或设备使用的团队，改为每 IDLE_SCAN_SECONDS 看一次
IDLE_SCAN_SECONDS = 60
OFFLINE_SECONDS = 60
STALE_SECONDS = 180
HANDOFF_GRACE = 90
NEW_OWNER_GRACE = 1800   # 刚按能力分好的任务，负责人还没打开过电脑端时先等一会儿，不立刻转给在线的人


def _rows(db, sql, args=()):
    return [dict(r) for r in db.execute(sql, args)]


def _lease_live(db, lease, now):
    if not lease:
        return False
    if store.executor_live(db, lease['member_id'], lease['node'], now, lease['run']):
        return True
    row = db.execute(
        "SELECT COALESCE(s.run,'') AS run FROM agent_runtime r LEFT JOIN executor_sessions s "
        "ON s.member_id=r.member_id AND s.node=r.node "
        "WHERE r.member_id=? AND r.node=? AND r.state='draining' AND r.seen>? "
        "AND NOT EXISTS (SELECT 1 FROM executor_controls c WHERE c.member_id=r.member_id "
        "AND c.node IN (r.node,'') AND c.paused=1)",
        (lease['member_id'], lease['node'], now - store.EXECUTOR_TTL)).fetchone()
    return bool(row and row['run'] == lease['run'])


def run_once(task_id=None, target=None, actor_id=None, note='', force=False, paper_id=None):
    """Check and apply within one transaction. Targets must have a live executor.

    Administrator locks protect normal balancing; a real interruption can override
    the lock. Previous failing owners are excluded until actual progress resumes.
    """
    now, changes, waiting, released = time.time(), [], [], []
    manual = task_id is not None
    import projects
    p = projects.current()
    if not manual and p and p['state'] != 'active':
        return dict(moves=[], waiting=[], released=[], paused=True)
    research = bool(p and p.get('kind') == 'research')
    if not manual and not force:
        last_scan = store.conf().get('recovery_scan_ts') or 0
        if now - last_scan < SCAN_SECONDS:
            return dict(moves=[], waiting=[], released=[])
    if not manual and paper_id is None:
        import humans
        humans.auto_delegate()
    with store.tx() as db:
        cfg = dict(store.DEFAULTS)
        cfg.update({r[0]: json.loads(r[1]) for r in db.execute('SELECT key,value FROM config')})
        if not manual and not force and now - (cfg.get('recovery_scan_ts') or 0) < SCAN_SECONDS:
            return dict(moves=[], waiting=[], released=[])
        if manual:
            actor = db.execute("SELECT name FROM members WHERE id=? AND role='admin'", (actor_id,)).fetchone()
            if not actor:
                raise PermissionError('需要管理员权限')
        else:
            db.execute("INSERT INTO config VALUES('recovery_scan_ts',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(now),))
        members = _rows(db, "SELECT id,name,skills,COALESCE(planned,0) AS planned FROM members WHERE role IN ('admin','member')")
        planned = {m['id'] for m in members if m['planned']}
        names = {m['id']: m['name'] for m in members}
        runtime = store.executor_status(db, now)
        paused_ctrl = {(r['member_id'], r['node']) for r in _rows(db, 'SELECT member_id,node,paused FROM executor_controls WHERE paused=1')}
        online = {mid for mid, r in runtime.items() if r['online'] and mid in names
                  and (mid, '') not in paused_ctrl and (mid, r.get('node', '')) not in paused_ctrl}
        tasks = [T._task(t) for t in _rows(db, 'SELECT * FROM tasks ORDER BY priority,id')]
        paper_tasks = {r['ref_id']: r for r in _rows(db, "SELECT * FROM paper_links WHERE kind='agent'")}
        leases = {r['task_id']: r for r in _rows(db, 'SELECT * FROM task_leases')}
        activity = {}
        for sql in ("SELECT task_id,MAX(ts) FROM events WHERE task_id IS NOT NULL AND kind NOT IN ('dispatch_wait','dispatch','assign') GROUP BY task_id",
                    "SELECT task_id,MAX(ts) FROM messages WHERE task_id IS NOT NULL AND kind='log' GROUP BY task_id",
                    'SELECT task_id,MAX(updated_at) FROM files WHERE task_id IS NOT NULL GROUP BY task_id'):
            for tid, ts in db.execute(sql):
                activity[tid] = max(activity.get(tid, 0), ts or 0)
        if manual and not any(t['id'] == task_id for t in tasks):
            raise ValueError('任务不存在')
        ratio = timing.calibration(tasks)['ratio']
        load = {m['id']: sum(max(1.0, timing.task_minutes(t, ratio) * (1 - t['progress'] / 100))
                            for t in tasks if t['assignee'] == m['id'] and t['status'] not in ('done', 'review', 'cancelled')) for m in members}
        for t in tasks:
            if manual and t['id'] != task_id:
                continue
            link=paper_tasks.get(t['id'])
            if paper_id is not None and (not link or link['paper_id']!=paper_id):
                continue
            if T.cloud_drafting(t):
                if manual:
                    raise ValueError('云端 AI 正在起草本章')
                continue
            if t['status'] in ('done', 'review', 'cancelled'):
                if manual:
                    raise ValueError('已完成、待验收或已取消的任务不能重配')
                continue
            if link and (problem := T.paper_execution_problem(t, db, now)):
                if manual:
                    raise ValueError(problem)
                continue
            old = t['assignee']
            if not manual and old in planned:   # 等本人加入，或由管理员手动改派
                message = f"等待 {names[old]} 加入后开工，也可以改派给其他成员"
                if t.get('recovery_note') != message:
                    db.execute('UPDATE tasks SET recovery_note=? WHERE id=?', (message, t['id']))
                continue
            if (not manual and not force and t['status'] == 'todo' and old in names and old not in runtime
                    and now - (t.get('created_at') or 0) < NEW_OWNER_GRACE):
                continue
            lease = leases.get(t['id'])
            leased = _lease_live(db, lease, now)
            expired_slot = bool(t['status'] == 'todo' and t.get('planned_end') and now >= t['planned_end'])
            has_sched_issue = bool(t['status'] == 'todo' and t.get('schedule_issue'))
            if manual:
                reason = note.strip()[:180] or '管理员手动重配'
            else:
                if t['status'] == 'todo' and T.scheduling.held(t):
                    if not expired_slot and not has_sched_issue:
                        if paper_id is None or old in online:
                            continue
                    elif old in online:
                        continue
                if old in online and t['status'] != 'blocked' and now - (t.get('recovery_at') or 0) < HANDOFF_GRACE:
                    continue
                last = max(activity.get(t['id'], 0), t.get('started_at') or 0, t.get('created_at') or now)
                if t['status'] == 'blocked':
                    reason = '任务受阻：' + (t.get('last_note') or '本地端报告受阻')[:140]
                elif old is None:
                    reason = '任务尚未分配'
                elif old in names and t['status'] == 'doing' and leased:
                    continue
                elif old not in names or (old not in online and (online or old in runtime or expired_slot or has_sched_issue or now - max(cfg.get('start_ts') or 0, t.get('created_at') or now) >= OFFLINE_SECONDS)):
                    if expired_slot:
                        reason = '错过排期窗口，需重新排期或改派'
                    elif has_sched_issue:
                        reason = '排期异常且负责人离线，需重新排期或改派'
                    else:
                        reason = '负责人 Agent 已停止或执行器心跳失联'
                elif leased:
                    continue
                elif t['status'] == 'doing' and not lease and now - last >= STALE_SECONDS:
                    reason = '任务超过 3 分钟没有进度、日志或代码提交'
                else:
                    continue
            tried = [] if manual else json.loads(t.get('recovery_tried') or '[]')
            candidates = [m for m in members if m['id'] in online and (m['id'] == target if target is not None else m['id'] != old and m['id'] not in tried)]
            if target is not None and not candidates:
                raise ValueError('目标成员的 Agent 未上线接任务，或已离开团队')
            # Another running writer of the same path must finish before handoff.
            active = [other for other in tasks if not T.cloud_drafting(other) and other['assignee'] in online]
            if T.running_conflict(dict(t, status='todo'), active):
                candidates = []
            if not candidates:
                message = reason + '；暂无其他可接手的在线成员，或文件目录存在并发冲突'
                if manual:
                    raise ValueError(message)
                if t.get('recovery_note') != message:
                    db.execute('UPDATE tasks SET recovery_note=? WHERE id=?', (message, t['id']))
                    db.execute('INSERT INTO events(ts,task_id,kind,msg) VALUES(?,?,?,?)', (now, t['id'], 'dispatch_wait', f"#{t['id']} {message}"[:500]))
                waiting.append(dict(task=t['id'], reason=message))
                continue
            import decision_hub
            by_id = {x['id']: x for x in tasks}
            upstream_owners = {by_id[d]['assignee'] for d in (t.get('deps') or []) if d in by_id and by_id[d].get('assignee')}
            recent_blocks = {}
            for other in tasks:
                if other['status'] == 'blocked' and other.get('assignee'):
                    recent_blocks[other['assignee']] = recent_blocks.get(other['assignee'], 0) + 1
            selected = min(candidates, key=lambda m: decision_hub.score_assignee(m, t, load, upstream_owners, recent_blocks))
            mid = selected['id']
            carry = (f"接手原因：{reason}。原进度 {t['progress']}%，先同步已有代码并继续。" + (t.get('last_note') or ''))[:300]
            attempted = list(dict.fromkeys(tried + ([old] if old else [])))
            clear_unscheduled = paper_id is not None and research and not t.get('planned_start')
            release_expired = (expired_slot or has_sched_issue) and not manual
            if release_expired or clear_unscheduled:
                issue = ''
                if T.scheduling.held(t):
                    released.append(t['id'])
            else:
                issue = '负责人已调整，请重新排期' if T.scheduling.held(t) else ''
            db.execute('DELETE FROM task_leases WHERE task_id=?', (t['id'],))
            # Only explicit manual target assignment locks the task; auto-recovery uses HANDOFF_GRACE cooldown
            # so tasks do not become permanently trapped out of dispatch/replan.
            locked = 1 if (manual and target is not None) else (0 if manual else int(bool(t.get('assignment_locked'))))
            prev_cstate = t.get('confirm_state') or 'auto'
            if mid != old:
                new_cstate = 'pending' if cfg.get('require_owner_confirm') else 'auto'
                confirmed_by, confirmed_at = None, None
            else:
                new_cstate = ('pending' if cfg.get('require_owner_confirm') else 'auto') if prev_cstate == 'declined' else prev_cstate
                confirmed_by = None if prev_cstate == 'declined' else t.get('confirmed_by')
                confirmed_at = None if prev_cstate == 'declined' else t.get('confirmed_at')
            db.execute("UPDATE tasks SET assignee=?,status='todo',assignment_locked=?,started_at=NULL,finished_at=NULL,blocked_at=NULL,attempts=0,last_note=?,recovery_at=?,recovery_note=?,recovery_tried=?,planned_start=NULL,planned_end=NULL,schedule_issue=?,confirm_state=?,confirmed_by=?,confirmed_at=? WHERE id=?",
                       (mid, locked, carry, now, reason, json.dumps(attempted), issue, new_cstate, confirmed_by, confirmed_at, t['id']))
            if mid != old and prev_cstate in ('confirmed', 'adjusted', 'declined'):
                prev_label = {'confirmed': '已确认', 'adjusted': '已确认并补充指导', 'declined': '已退回'}.get(prev_cstate, prev_cstate)
                db.execute('INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)',
                           (now, actor_id, t['id'], 'confirm_reset',
                            f"改派 #{t['id']}「{t['title']}」：原负责人 {names.get(old, '未分配')} 确认状态（{prev_label}）已重置为 {new_cstate}"[:500]))
            if link and link['category']=='writing':
                sid=next(iter(json.loads(link['sections'] or '[]')),None)
                # Running Agent ownership can move; only change editorial ownership before anyone has written.
                db.execute("UPDATE paper_sections SET owner=?,reviewer=CASE WHEN reviewer=? THEN ? ELSE reviewer END,reason=? "
                           "WHERE id=? AND owner=? AND status='todo' AND words=0 AND COALESCE(lock_until,0)<=?",
                           (mid,mid,next((m for m in sorted(names) if m!=mid),None),'写作 Agent 已接手',sid,old,now))
            who = actor['name'] if manual else '自动调度'
            message = f"{who} 重配 #{t['id']}「{t['title']}」：{names.get(old, '未分配')} → {selected['name']}（{reason}）"
            db.execute('INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)', (now, actor_id, t['id'], 'dispatch', message[:500]))
            cost = max(1.0, timing.task_minutes(t, ratio) * (1 - t['progress'] / 100))
            load[mid] += cost
            if old in load:
                load[old] -= cost
            t.update(assignee=mid, status='todo', confirm_state=new_cstate)
            changes.append(dict(task=t['id'], title=t['title'], **{'from': old, 'to': mid}, reason=reason))
        if changes:
            for k, v in dict(dispatch_ts=now, dispatch_note=f"{'管理员重配' if manual else '自动异常调度'}：已调整 {len(changes)} 个任务").items():
                db.execute('INSERT INTO config VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (k, json.dumps(v, ensure_ascii=False)))
    return dict(moves=changes, waiting=waiting, released=released)


def try_recover():
    try:
        return run_once(force=True)
    except Exception:
        logging.exception('Task recovery failed for team %s', store.team_id())


_watch_pid = None
_watch_lock = threading.Lock()


_scanned = {}


def _due(tid, order, now):
    """正在使用的团队每轮都扫描；空闲团队每分钟一次，并错开时间避免集中查询。"""
    last = _scanned.get(tid)
    active = store._last_active.get(tid)
    if last is None:   # 启动后的第一轮全部扫描，恢复被中断的工作
        _scanned[tid] = now - (order % (IDLE_SCAN_SECONDS // SCAN_SECONDS)) * SCAN_SECONDS
        return True
    if tid == 'legacy' or active is not None and now - active < IDLE_AFTER or now - last >= IDLE_SCAN_SECONDS - 1:
        _scanned[tid] = now
        return True
    return False


def _watch():
    store._background.set(True)
    while True:
        try:
            accounts.prepare_spares()
            paths = [('legacy', store.DB_PATH)]
            root = os.path.join(store.STORAGE, 'teams')
            if os.path.isdir(root):
                paths += [(tid, store.database_path(tid)) for tid in os.listdir(root) if re.fullmatch('[a-f0-9]{32}', tid)]
            now = time.monotonic()
            for order, (tid, path) in enumerate(paths):
                if not _due(tid, order, now):
                    continue
                if not os.path.exists(os.path.join(os.path.dirname(path), '.dissolved')) and store.database_exists(path):
                    try:
                        with store.team_scope(tid), store.memo():
                            import projects
                            import features
                            try:
                                features.migrate_team()
                            except Exception:
                                logging.exception('Feature migration failed for team %s', tid)
                            # 第 05 段：主动提醒开关关闭时跳过 radar、简报和日报的定时任务
                            try:
                                proactive_on = features.feature_enabled(tid, 'proactive')
                            except Exception:
                                logging.exception('Proactive switch check failed for team %s', tid)
                                proactive_on = False
                            if proactive_on:
                                import proactive
                                proactive.tick()   # 主动式 AI 信号评估：按周期或被标记时执行，多进程只执行一次
                                import brief
                                try:
                                    brief.tick()   # 每日/每周简报：到点生成，period 唯一键保证多进程只生成一次
                                except Exception:
                                    logging.exception('Brief tick failed for team %s', tid)
                            import channels
                            try:
                                channels.tick()   # 群机器人队列：到期投递、失败退避重试、超限合并
                            except Exception:
                                logging.exception('Channel tick failed for team %s', tid)
                            if proactive_on:
                                import daily
                                try:
                                    daily.tick()   # 第 18 步：成员今日计划与日报草稿，按成员时区到点生成，唯一键保证不重复
                                except Exception:
                                    logging.exception('Daily tick failed for team %s', tid)
                            from channels import mail
                            try:
                                mail.tick()   # 邮件队列：到期发送、失败退避重试
                            except Exception:
                                logging.exception('Mail tick failed for team %s', tid)
                            if tid == 'legacy':
                                try:
                                    accounts.purge_tick()   # 第 15 段：解散 7 天后清理团队数据，每天一次
                                except Exception:
                                    logging.exception('Purge tick failed')
                                import orgs as org
                                try:
                                    org.tick()   # 第 19 步：组织日报 / 周报（每轮只在 legacy 轮次执行一次）
                                except Exception:
                                    logging.exception('Org tick failed')
                                import goals
                                try:
                                    goals.tick()   # 第 20 步：目标级规则每 5 分钟评估一次，新偏差生成调整方案
                                except Exception:
                                    logging.exception('Goal tick failed')
                            if tid != 'legacy':
                                import memory
                                try:
                                    memory.tick()   # 第 23 步：经验候选（每个团队 10 分钟一次，只写候选，审核后才入库）
                                except Exception:
                                    logging.exception('Memory tick failed for team %s', tid)
                                import model_account
                                try:
                                    model_account.tick()
                                except Exception:
                                    logging.exception('Model account check failed for team %s', tid)
                            for p in projects.listing():
                                with store.project_scope(p['id']):
                                    T.retry_deliveries()
                                    run_once()
                                    if p['state'] == 'active':
                                        import twin
                                        try:
                                            twin.tick()   # 第 21 步：认领建议（每个项目 10 分钟一次，只写建议不改任务）
                                        except Exception:
                                            logging.exception('Twin tick failed for team %s', tid)
                                        import git_external
                                        try:
                                            git_external.tick()   # 第 26 步：外部仓库为主的项目：推任务分支、建 PR/MR、轮询兜底
                                        except Exception:
                                            logging.exception('External git tick failed for team %s', tid)
                                    if p['state'] == 'active':
                                        import paper_work
                                        paper_work.start_cloud_draft()
                    except Exception:
                        logging.exception('Recovery scan failed for team %s', tid)
        except Exception:
            logging.exception('Recovery watchdog scan failed')
        time.sleep(SCAN_SECONDS)


def install(app):
    @app.before_request
    def start_watchdog():
        global _watch_pid
        import sys
        if app.testing or 'pytest' in sys.modules or 'unittest' in sys.modules:
            return
        with _watch_lock:
            if _watch_pid != os.getpid():
                _watch_pid = os.getpid()
                threading.Thread(target=_watch, name='task-recovery', daemon=True).start()

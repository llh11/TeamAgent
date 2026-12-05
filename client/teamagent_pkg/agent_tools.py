"""Agent 文件读写/搜索/同步、人工转交、进度汇报与独立审核 Mixin。"""
import argparse
import base64
import fnmatch
import hashlib
import json
import os
import re
import time

import teamctl
from .config import READ_CAP, _key, _skip_sync, _ta, _truthy
from .llm_client import LLMError, _to_int, llm_chat
from .protocol import extract_json
from .sandbox import in_owns, read_text_file, safe_join

class AgentToolsMixin:
    def pull(self, cfg):
        with self.lock:
            try:
                ok = teamctl.cmd_pull(argparse.Namespace(quiet=True), cfg)
            except SystemExit:
                ok = False
            except Exception as e:  # noqa: BLE001
                ok = False
                self.log_limited("pull", f"  同步云端代码异常: {e}")
        if ok is False:
            self.log_limited("pullfail", "  同步云端代码失败(稍后重试)")
        return ok

    def owned_state(self, cfg, st, task):
        return {rel: v for rel, v in st["files"].items()
                if not v.get("deleted") and in_owns(rel, task["owns"]) and not _skip_sync(rel)}

    def dirty_files(self, cfg, task):
        """owns 内与已提交状态不一致的文件(新增/修改/本地缺失)。"""
        with self.lock:
            st = teamctl.load_state(cfg)
            files = teamctl.local_files(cfg["dir"])
            bad = []
            for rel, full in files.items():
                if not in_owns(rel, task["owns"]) or _skip_sync(rel):
                    continue
                known = st["files"].get(rel)
                try:
                    with open(full, "rb") as fh:
                        h = teamctl.sha(fh.read())
                except OSError:
                    continue
                if not known or known.get("sha") != h:
                    bad.append(rel)
            for rel in self.owned_state(cfg, st, task):
                if rel not in files:
                    bad.append(rel + "(本地已删除)")
            return bad

    def verification_snapshot(self, cfg, task):
        paths = teamctl.local_files(cfg['dir'])
        scope = [*task['owns'], *(task.get('dep_owns') or [])] if task['owns'] else []
        records = []
        for rel, full in sorted(paths.items()):
            if not _skip_sync(rel) and in_owns(rel, scope):
                with open(full, 'rb') as source:
                    records.append((rel, teamctl.sha(source.read())))
        return teamctl.sha(json.dumps(records, ensure_ascii=False).encode())

    def push(self, cfg, task, msg, touched=()):
        """只提交 owns 范围内的改动(含本地已删除的文件)。返回 (已提交文件数, 说明列表, 是否有提交成功)。"""
        with self.lock:
            st = teamctl.load_state(cfg)
            files = teamctl.local_files(cfg["dir"])
            changed, hold = [], []
            for rel, full in files.items():
                if not in_owns(rel, task["owns"]) or _skip_sync(rel):
                    continue
                try:
                    with open(full, "rb") as fh:
                        data = fh.read()
                except OSError:
                    continue
                local_sha = teamctl.sha(data)
                known = st["files"].get(rel)
                if known and known["sha"] == local_sha and rel not in st.get("conflicts", {}):
                    continue
                base = teamctl.push_baseline(st, rel, local_sha, rel in touched)
                if base is None:
                    hold.append(rel)
                else:
                    changed.append({"path": rel, "content_b64": base64.b64encode(data).decode(), "base_rev": base})
            tracked = self.owned_state(cfg, st, task).keys() | {
                rel for rel in st.get("conflicts", {}) if in_owns(rel, task["owns"]) and not _skip_sync(rel)}
            for rel in tracked - files.keys():
                disk_path = safe_join(cfg["dir"], rel)
                if not disk_path or os.path.exists(disk_path):
                    continue
                base = teamctl.push_baseline(st, rel, None, rel in touched)
                if base is None:
                    hold.append(rel)
                else:
                    changed.append({"path": rel, "delete": True, "base_rev": base})
            hold_notes = [f"冲突 {p} 尚未解决: 先 read {p}.theirs 与 {p}，合并后重新 write {p}" for p in hold]
            if not changed:
                return 0, hold_notes, bool(self.owned_state(cfg, st, task))
            r = self.call(cfg, "/api/repo/push", {"task_id": task["id"], "message": msg, "files": changed})
            if not r or not r.get("ok"):
                return 0, hold_notes + ["提交失败: " + ((r or {}).get("error") or "连不上 hub")], False
            teamctl.record_pushed(st, r, changed)
            notes = hold_notes + [f"拒绝 {x.get('path')}: {x.get('reason')}" for x in r.get("rejected") or []]
            for x in r.get("conflicts") or []:
                p = x.get("path", "")
                target = teamctl.inside_dir(cfg["dir"], p + ".theirs") if p else None
                if not target:
                    notes.append(f"冲突路径非法，已忽略: {p}")
                    continue
                try:
                    if x.get("server_deleted"):
                        notes.append(f"冲突 {p}: 云端已删除，请核对并处理本地版本")
                    else:
                        teamctl.atomic_write(target, base64.b64decode(x.get("server_content_b64") or ""))
                        notes.append(f"冲突 {p}: 云端已有更新版本，已另存为 {p}.theirs，请读取并合并后重写")
                except (OSError, ValueError):
                    notes.append(f"冲突 {p}: 云端已有更新版本(无法保存副本)")
            teamctl.save_state(cfg, st)
            n = len(r.get("accepted") or [])
            self.stats["pushed"] += n
            return n, notes, bool(n or r.get("unchanged"))

    # ---- 动作执行 ----
    def do_writes(self, cfg, task, entries, seen, notes):
        wrote = []
        if entries is None:
            return wrote
        if not isinstance(entries, list):
            notes.append("write 必须是数组，已忽略")
            return wrote
        for f in entries:
            if not isinstance(f, dict) or not isinstance(f.get("path"), str) or not isinstance(f.get("content"), str):
                notes.append("write 条目格式错误: 必须是 {\"path\":字符串,\"content\":字符串}，已忽略")
                continue
            rel = f["path"].replace("\\", "/").lstrip("/")
            full = safe_join(cfg["dir"], rel) if rel else None
            if not full or teamctl.ignored(rel) or not in_owns(rel, task["owns"]):
                notes.append(f"拒绝写入 {rel}: 不在 owns {task['owns']} 内或路径非法")
                continue
            try:
                if os.path.isdir(full):
                    notes.append(f"拒绝写入 {rel}: 该路径是目录")
                    continue
                key = _key(rel)
                content = f["content"]
                new_len = len(content.encode("utf-8"))
                if os.path.isfile(full):
                    old = os.path.getsize(full)
                    if old > 0 and key not in seen:
                        notes.append(f"拒绝写入 {rel}: 已存在且你还没有完整读过它，请先 read 该文件再改写")
                        continue
                    if old > 0 and new_len < old * 0.3 and not _truthy(f.get("allow_shrink")):
                        notes.append(f"拒绝写入 {rel}: 新内容({new_len}B)不足原文件({old}B)的30%，疑似丢内容；确需缩小请在该条目加 \"allow_shrink\":true")
                        continue
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(content)
                seen.add(key)
                wrote.append(rel)
            except OSError as e:
                notes.append(f"写入 {rel} 失败: {e}")
        return wrote

    def do_edits(self, cfg, task, entries, seen, notes):
        """Surgical search-and-replace editing inside task owns — handles arbitrarily large files cleanly."""
        edited = []
        if entries is None:
            return edited
        if not isinstance(entries, list):
            entries = [entries]
        for f in entries:
            if not isinstance(f, dict) or not isinstance(f.get("path"), str) or not isinstance(f.get("old_text"), str) or not isinstance(f.get("new_text"), str):
                notes.append('edit 条目格式错误: 必须是 {"path":字符串,"old_text":字符串,"new_text":字符串}')
                continue
            rel = f["path"].replace("\\", "/").lstrip("/")
            full = safe_join(cfg["dir"], rel) if rel else None
            if not full or teamctl.ignored(rel) or not in_owns(rel, task["owns"]):
                notes.append(f"拒绝编辑 {rel}: 不在 owns {task['owns']} 内或路径非法")
                continue
            if not os.path.isfile(full):
                notes.append(f"拒绝编辑 {rel}: 文件不存在（新建文件请用 write）")
                continue
            old_text, new_text = f["old_text"], f["new_text"]
            if not old_text:
                notes.append(f"拒绝编辑 {rel}: old_text 不能为空")
                continue
            try:
                content = read_text_file(full)
                if content is None:
                    notes.append(f"拒绝编辑 {rel}: 二进制文件无法编辑")
                    continue
                norm_content = content.replace("\r\n", "\n")
                norm_old = old_text.replace("\r\n", "\n")
                norm_new = new_text.replace("\r\n", "\n")
                count = norm_content.count(norm_old)
                if count == 0:
                    notes.append(f"编辑 {rel} 失败: 未找到精确匹配的 old_text，请先 read 该文件核对上下文")
                    continue
                replace_all = _truthy(f.get("replace_all"))
                if count > 1 and not replace_all:
                    notes.append(f"编辑 {rel} 失败: old_text 出现了 {count} 次，请补充更多上下文使其唯一，或设置 replace_all:true")
                    continue
                updated = norm_content.replace(norm_old, norm_new) if replace_all else norm_content.replace(norm_old, norm_new, 1)
                with open(full, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(updated)
                seen.add(_key(rel))
                edited.append(rel)
            except OSError as e:
                notes.append(f"编辑 {rel} 失败: {e}")
        return edited

    def do_deletes(self, cfg, task, items, notes):
        deleted = []
        if not items:
            return deleted
        if not isinstance(items, list):
            items = [items]
        for raw in items[:10]:
            rel = str(raw or "").replace("\\", "/").lstrip("/")
            full = safe_join(cfg["dir"], rel) if rel else None
            if not full or teamctl.ignored(rel) or not in_owns(rel, task["owns"]):
                notes.append(f"拒绝删除 {rel}: 不在 owns {task['owns']} 内或路径非法")
                continue
            if not os.path.isfile(full):
                notes.append(f"删除 {rel} 跳过: 文件不存在或为目录")
                continue
            try:
                os.remove(full)
                deleted.append(rel)
            except OSError as e:
                notes.append(f"删除 {rel} 失败: {e}")
        return deleted

    def do_grep(self, cfg, items):
        if not isinstance(items, list):
            items = [items]
        out = []
        root = cfg["dir"]
        for it in items[:4]:
            if isinstance(it, str):
                pat, rel_dir, glob_pat, cap = it, ".", "", 40
            elif isinstance(it, dict) and isinstance(it.get("pattern"), str):
                pat = it["pattern"]
                rel_dir = str(it.get("path") or ".").replace("\\", "/").strip() or "."
                glob_pat = str(it.get("glob") or "").strip()
                cap = max(1, min(100, _to_int(it.get("max_results"), 40)))
            else:
                out.append("### grep (参数无效)")
                continue
            base = root if rel_dir in ("", ".", "./") else safe_join(root, rel_dir)
            if not base or not os.path.exists(base):
                out.append(f"### grep {pat}\n[路径不存在或非法: {rel_dir}]")
                continue
            try:
                rx = re.compile(pat)
            except re.error:
                rx = re.compile(re.escape(pat))
            hits = []
            targets = [base] if os.path.isfile(base) else []
            if os.path.isdir(base):
                for d, dirs, fs in os.walk(base):
                    dirs[:] = sorted(x for x in dirs if not teamctl.ignored(x))
                    for fn in sorted(fs):
                        if glob_pat and not fnmatch.fnmatch(fn, glob_pat):
                            continue
                        full = os.path.join(d, fn)
                        rel = os.path.relpath(full, root).replace("\\", "/")
                        if not teamctl.ignored(rel) and os.path.getsize(full) <= 1024 * 1024:
                            targets.append(full)
            for full in targets:
                if len(hits) >= cap:
                    break
                try:
                    txt = read_text_file(full)
                except OSError:
                    continue
                if txt is None:
                    continue
                rel = os.path.relpath(full, root).replace("\\", "/")
                for lineno, line in enumerate(txt.splitlines(), 1):
                    if rx.search(line):
                        hits.append(f"{rel}:{lineno}: {line[:200]}")
                        if len(hits) >= cap:
                            break
            body = "\n".join(hits) if hits else "(无匹配)"
            if len(hits) >= cap:
                body += f"\n... (已达上限 {cap} 条)"
            out.append(f"### grep `{pat}` in {rel_dir}\n{body}")
        return out

    def do_glob(self, cfg, items):
        if not isinstance(items, list):
            items = [items]
        out = []
        root = cfg["dir"]
        for it in items[:4]:
            if isinstance(it, str):
                pat, rel_dir = it, "."
            elif isinstance(it, dict) and isinstance(it.get("pattern"), str):
                pat = it["pattern"]
                rel_dir = str(it.get("path") or ".").replace("\\", "/").strip() or "."
            else:
                out.append("### glob (参数无效)")
                continue
            base = root if rel_dir in ("", ".", "./") else safe_join(root, rel_dir)
            if not base or not os.path.isdir(base):
                out.append(f"### glob {pat}\n[目录不存在或非法: {rel_dir}]")
                continue
            matched = []
            for d, dirs, fs in os.walk(base):
                dirs[:] = sorted(x for x in dirs if not teamctl.ignored(x))
                for fn in sorted(fs):
                    full = os.path.join(d, fn)
                    rel = os.path.relpath(full, root).replace("\\", "/")
                    if teamctl.ignored(rel):
                        continue
                    rel_from_base = os.path.relpath(full, base).replace("\\", "/")
                    if fnmatch.fnmatch(rel_from_base, pat) or fnmatch.fnmatch(fn, pat) or (pat.startswith("**/") and fnmatch.fnmatch(rel_from_base, pat[3:])):
                        matched.append(rel)
                        if len(matched) >= 200:
                            break
                if len(matched) >= 200:
                    break
            out.append(f"### glob `{pat}` in {rel_dir}\n" + ("\n".join(matched) if matched else "(无匹配)"))
        return out

    def human_request_action(self, cfg, item, tid):
        if not isinstance(item, dict) or not str(item.get("title") or "").strip():
            raise ValueError('human_request 须包含 title，如 {"title":"...","detail":"...","accept":"..."}')
        acc = item.get("accept")
        criteria = [str(x).strip() for x in acc if str(x).strip()] if isinstance(acc, list) else ([str(acc).strip()] if str(acc or "").strip() else ["结果已提供并可供任务继续使用"])
        r = self.call(cfg, "/api/human/tasks", {
            "title": str(item["title"]).strip()[:120],
            "detail": str(item.get("detail") or "")[:2000],
            "criteria": criteria,
            "source": "agent",
            "source_task": tid,
            "execution_mode": "human",
        })
        if not isinstance(r, dict) or not r.get("ok"):
            raise ValueError((r or {}).get("error") or "创建人员协助任务失败")
        return f"已创建人员任务 #{r.get('task_id')}，等待人工处理"

    def do_reads(self, cfg, items, seen, partial):
        if not isinstance(items, list):
            items = [items]
        out = []
        for it in items[:5]:
            start_line, end_line = None, None
            if isinstance(it, str):
                rel, start = it, 0
            elif isinstance(it, dict) and isinstance(it.get("path"), str):
                rel, start = it["path"], max(0, _to_int(it.get("from"), 0))
                if it.get("start_line") is not None or it.get("end_line") is not None:
                    start_line = max(1, _to_int(it.get("start_line"), 1))
                    end_line = _to_int(it.get("end_line"), start_line + 199)
            else:
                out.append("### (无效的 read 条目，应为路径字符串或 {\"path\":..,\"start_line\":1,\"end_line\":200})")
                continue
            rel = rel.replace("\\", "/").lstrip("/")
            full = safe_join(cfg["dir"], rel) if rel else None
            if not full or (teamctl.ignored(rel) and not rel.endswith(".theirs")):
                out.append(f"### {rel}\n[路径非法或不允许读取]")
                continue
            if os.path.isdir(full):
                out.append(f"### {rel}\n[这是目录，请用 ls]")
                continue
            if not os.path.isfile(full):
                out.append(f"### {rel}\n[文件不存在]")
                continue
            try:
                txt = read_text_file(full)
            except OSError as e:
                out.append(f"### {rel}\n[读取失败: {e}]")
                continue
            if txt is None:
                out.append(f"### {rel}\n[二进制文件，无法显示]")
                continue
            n, key = len(txt), _key(rel)
            if start_line is not None:
                lines = txt.splitlines()
                total_lines = len(lines)
                s_idx = min(total_lines, start_line - 1)
                e_idx = min(total_lines, max(start_line, end_line or (start_line + 199)))
                kept, chars_used, actual_end, truncated = [], 0, s_idx, False
                for i in range(s_idx + 1, e_idx + 1):
                    entry = f"{i}: {lines[i - 1]}"
                    add_len = len(entry) + (1 if kept else 0)
                    if kept and chars_used + add_len > READ_CAP:
                        truncated = True
                        break
                    if not kept and len(entry) > READ_CAP:
                        kept.append(entry[:READ_CAP])
                        actual_end = i
                        truncated = True
                        break
                    kept.append(entry)
                    chars_used += add_len
                    actual_end = i
                numbered = "\n".join(kept)
                if truncated:
                    numbered += f'\n[单次输出已截断于第 {actual_end} 行，未读完该文件，禁止整文件 write；请用 {{"path":"{rel}","start_line":{actual_end + 1},"end_line":{min(total_lines, actual_end + 200)}}} 继续读取，或用 edit 局部修改]'
                    seen.discard(key)
                elif s_idx == 0 and actual_end >= total_lines:
                    seen.add(key)
                else:
                    seen.discard(key)
                out.append(f"### {rel} (lines {s_idx + 1}-{actual_end} of {total_lines})\n{numbered}" if numbered else f"### {rel} (共{total_lines}行，范围为空)")
                continue
            end = min(n, start + READ_CAP)
            chunk = txt[start:end]
            if end < n:
                chunk += f'\n[已截断,共{n}字符,用 {{"path":"{rel}","from":{end}}} 继续，或用 start_line/end_line 按行读取]'
                if start == 0 or partial.get(key) == start:
                    partial[key] = end
                seen.discard(key)
            else:
                if start == 0 or partial.get(key) == start:    # 从头连续读到结尾才算完整看过
                    seen.add(key)
                partial.pop(key, None)
            out.append(f"### {rel}\n{chunk}" if chunk else f"### {rel}\n(空文件或偏移超出末尾，共{n}字符)")
        if len(items) > 5:
            out.append("(每步最多读 5 个文件，其余已忽略)")
        return out

    @staticmethod
    def accept_total(task):
        a = task.get("accept")
        if isinstance(a, list):
            return len([x for x in a if str(x).strip()])
        if isinstance(a, str):
            items = [x for x in re.split(r"[\n;；]+|(?:^|\s)\d+[.、)）]\s*", a) if x and x.strip()]
            return len(items)
        return 0

    def step_progress(self, task, act, pct, pushed_ok, floor):
        """进度 = max(模型自报, 验收项完成比例); push 成功之前最多 60; 同一次尝试内不回退。"""
        total = self.accept_total(task)
        ad = act.get("accept_done")
        if isinstance(ad, list):
            ad = len(ad)
        ratio = 0
        if total and not isinstance(ad, bool):
            ratio = int(max(0, min(total, _to_int(ad, 0))) * 99 / total)
        cap = 99 if pushed_ok else 60
        return min(cap, max(pct, ratio, floor))

    def report_done(self, cfg, tid, note, tries=5):
        """向 Hub 报告成果，返回 True（完成）、'review'（人审）或 False。"""
        for i in range(tries):
            snapshot = self.call(cfg, f'/api/tasks/{tid}')
            current = (snapshot or {}).get('task') or {}
            if current.get('status') in ('done', 'review') and current.get('assignee') == getattr(self, '_task_owners', {}).get(tid):
                self.pending_done.pop(tid, None)
                return 'review' if current['status'] == 'review' else True
            if not self.still_assigned(cfg, tid):
                return False
            r = self.call(cfg, f"/api/tasks/{tid}/progress", {"status": "done", "note": str(note)[:200]})
            if isinstance(r, dict) and r.get("ok"):
                if r.get('status') == 'review':
                    return 'review'
                if r.get('delivery') == 'pending':
                    self.log(f'  #{tid} 任务状态已完成，成果归档正在重试')
                return True
            if isinstance(r, dict):
                self.log_limited(f"done{tid}", f"  #{tid} hub 拒绝完成汇报: {r.get('error')}", 30)
            if i < tries - 1 and self.stop.wait(min(2 ** (i + 1), 20)):
                break
        return False

    def finish_review_submission(self, tid, title):
        self.log(f'  #{tid} {title} 已提交，等待独立人工终审')
        self.emit('progress', task_id=tid, status='review', progress=99, note='已提交，等待人工终审')

    def independent_review(self, cfg, tid, checks=()):
        response = self.call(cfg, f'/api/tasks/{tid}/agent-review', {'verification': list(checks)}) or {}
        if not response.get('ok'):
            return None, response.get('error') or '无法提交独立审核'
        if response.get('result'):return response['result'], ''
        jid=response.get('job_id')
        end=time.monotonic()+135
        while jid and time.monotonic()<end and not self.stop.is_set():
            job=(self.call(cfg,f'/api/jobs/{jid}') or {}).get('job') or {}
            if job.get('state')=='done':return job.get('result') or {}, ''
            if job.get('state')=='failed':return None, (job.get('result') or {}).get('error','独立审核失败')
            if self.stop.wait(2):break
        return None,'独立审核未返回，已保留成果供续做'

    def finish_done(self, tid, title):
        self.emit('progress',task_id=tid,status='done',progress=100)
        self.stats["done"] += 1
        self.log(f"✔ 完成任务 #{tid} {title}")
        self.pending_done.pop(tid, None)

    # ---- 单个任务 ----
    def still_assigned(self, cfg, tid, expected=None):
        r = self.call(cfg, f'/api/tasks/{tid}')
        if r is None:
            # Transient network blip: do not abort an in-progress task on a single unreachable check
            self.log_limited(f'netblip{tid}', f'  #{tid} 暂时无法连接 hub 核对归属，继续当前步骤', 30)
            return True
        current = r.get('task') or {}
        me = expected if expected is not None else getattr(self, '_task_owners', {}).get(tid)
        valid = bool(current and r.get('execution_allowed', True) and current.get('assignee') == me and current.get('status') not in ('done', 'review'))
        if not valid:
            self._release_task(tid)
            self.log_limited(f'reassigned{tid}', f'■ #{tid} 已改派、结束或执行已暂停，停止本次执行', 30)
        return valid


"""Direction 3: Cloud-Edge Hybrid Runner Pool & Research Reproducible Container Manifest."""
import hashlib
import json
import re
import tempfile
import time
import zipfile

from flask import Blueprint, request, send_file

import humans
import paper_work
import papers
import repo
import store
from auth import fail, member_required, ok
from humans.assets import _blob

bp = Blueprint("runners", __name__)

RUNNER_TTL = 90
_LOCAL_TRIGGERS = re.compile(r"\b(gpu|cuda|nvidia|local[-_ ]?only|intranet|private[-_ ]?data)\b|私有数据|内网|本地显卡|本地算力", re.I)


def _runner_view(r, now):
    caps = json.loads(r["capabilities"] or "[]") if isinstance(r["capabilities"], str) else (r["capabilities"] or [])
    online = (now - (r["last_seen"] or 0)) < RUNNER_TTL and r["status"] != "offline"
    return {
        "id": r["id"],
        "kind": r["kind"],
        "label": r["label"],
        "capabilities": caps,
        "status": r["status"] if online else "offline",
        "online": online,
        "max_slots": r["max_slots"],
        "active_slots": r["active_slots"],
        "available_slots": max(0, (r["max_slots"] or 1) - (r["active_slots"] or 0)) if online else 0,
        "last_seen": r["last_seen"],
    }


@bp.get("/api/runners")
@member_required()
def runners_list():
    now = time.time()
    rows = store.rows("SELECT * FROM runner_nodes ORDER BY kind, id")
    items = [_runner_view(r, now) for r in rows]
    summary = {
        "cloud_online": sum(1 for x in items if x["kind"] == "cloud" and x["online"]),
        "local_online": sum(1 for x in items if x["kind"] == "local" and x["online"]),
        "total_available_slots": sum(x["available_slots"] for x in items),
    }
    return ok(runners=items, summary=summary)


@bp.post("/api/runners/register")
@member_required(admin=True)
def runners_register():
    d = request.get_json(silent=True) or {}
    rid = re.sub(r"[^A-Za-z0-9._-]", "", str(d.get("id") or ""))[:64]
    kind = str(d.get("kind") or "cloud").strip().lower()
    if not rid:
        return fail("请提供 Runner ID")
    if kind not in ("cloud", "local"):
        return fail("Runner 类型仅支持 cloud 或 local")
    label = str(d.get("label") or rid).strip()[:120]
    caps = [str(x).strip().lower()[:40] for x in (d.get("capabilities") or []) if str(x).strip()][:20]
    try:
        max_slots = max(1, min(32, int(d.get("max_slots") or 2)))
    except (ValueError, TypeError):
        return fail("max_slots 必须是整数", 400)
    now = time.time()
    store.run(
        "INSERT INTO runner_nodes(id, kind, label, capabilities, status, max_slots, active_slots, last_seen, meta) "
        "VALUES(?,?,?,?, 'ready', ?, 0, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET kind=excluded.kind, label=excluded.label, capabilities=excluded.capabilities, "
        "status='ready', max_slots=excluded.max_slots, last_seen=excluded.last_seen, meta=excluded.meta",
        (rid, kind, label, json.dumps(caps, ensure_ascii=False), max_slots, now, json.dumps(d.get("meta") or {}, ensure_ascii=False)[:1000]),
    )
    humans.audit("runner.register", f"runner:{rid}", {"kind": kind, "capabilities": caps, "max_slots": max_slots})
    return ok(runner=_runner_view(store.row("SELECT * FROM runner_nodes WHERE id=?", (rid,)), now))


@bp.post("/api/runners/heartbeat")
@member_required()
def runners_heartbeat():
    d = request.get_json(silent=True) or {}
    rid = str(d.get("id") or "").strip()[:64]
    row = store.row("SELECT * FROM runner_nodes WHERE id=?", (rid,))
    if not row:
        return fail("Runner 未注册", 404)
    status = str(d.get("status") or "ready").strip().lower()
    if status not in ("ready", "busy", "draining", "offline"):
        status = "ready"
    try:
        active = max(0, min(row["max_slots"], int(d.get("active_slots") or 0)))
    except (ValueError, TypeError):
        return fail("active_slots 必须是整数", 400)
    now = time.time()
    store.run("UPDATE runner_nodes SET status=?, active_slots=?, last_seen=? WHERE id=?", (status, active, now, rid))
    return ok(runner=_runner_view(store.row("SELECT * FROM runner_nodes WHERE id=?", (rid,)), now))


def route_task(task_text, *, prefer_local=False):
    """Route a task between local edge runners (GPU/private data) and 7x24 cloud runners."""
    now = time.time()
    needs_local = bool(prefer_local or _LOCAL_TRIGGERS.search(task_text or ""))
    runners = [_runner_view(r, now) for r in store.rows("SELECT * FROM runner_nodes ORDER BY id")]
    online = [r for r in runners if r["online"] and r["status"] == "ready" and r["available_slots"] > 0]
    if needs_local:
        local = [r for r in online if r["kind"] == "local"]
        if local:
            chosen = max(local, key=lambda r: r["available_slots"])
            return {"target": "local", "runner": chosen, "reason": "任务涉及 GPU/私有数据/内网环境，建议使用本地算力节点"}
        return {"target": "local", "runner": None, "reason": "任务需要本地算力/内网节点，当前无在线本地 Runner"}
    cloud = [r for r in online if r["kind"] == "cloud"]
    if cloud:
        chosen = max(cloud, key=lambda r: r["available_slots"])
        return {"target": "cloud", "runner": chosen, "reason": "常规任务可考虑使用可用的云端 Runner"}
    local = [r for r in online if r["kind"] == "local"]
    if local:
        chosen = max(local, key=lambda r: r["available_slots"])
        return {"target": "local", "runner": chosen, "reason": "云端 Runner 空闲不足，建议使用在线本地节点"}
    return {"target": "local", "runner": None, "reason": "暂无在线 Runner"}


@bp.post("/api/runners/route")
@member_required()
def runners_route():
    d = request.get_json(silent=True) or {}
    text = f"{d.get('title', '')} {d.get('detail', '')} {' '.join(d.get('tags') or [])}"
    decision = route_task(text, prefer_local=bool(d.get("prefer_local")))
    return ok(**decision)


def _repro_inputs(pid, links):
    asset_ids = set()
    for section in store.rows('SELECT materials FROM paper_sections WHERE paper_id=?', (pid,)):
        asset_ids.update(papers._json(section['materials'], []))
    for link in links:
        asset_ids.update(papers._json(link['input_assets'], []))
        for step in papers._json(link['block_steps'], []):
            asset_ids.update(step.get('input_assets') or [])
        if link['kind'] == 'asset':
            asset_ids.add(link['ref_id'])
        if link['kind'] == 'human':
            approved = store.row(
                "SELECT assets FROM human_submissions WHERE task_id=? AND state='approved' ORDER BY id DESC LIMIT 1",
                (link['ref_id'],),
            )
            if approved:
                asset_ids.update(papers._json(approved['assets'], []))
    assets = []
    for aid in sorted(aid for aid in asset_ids if type(aid) is int and aid > 0):
        asset = humans.get_asset(aid)
        if not asset or asset['state'] not in ('shared', 'approved', 'superseded'):
            continue
        name = humans._safe_name(asset['name'])
        if name in ('.', '..'):
            name = 'file'
        assets.append(dict(id=aid, name=asset['name'], sha256=asset['sha'], size=asset['size'],
                           mime=asset['mime'], path=f'data/{aid}/{name}'))
    return assets


def _repro_zip(files, manifest, manifest_bytes, dockerfile):
    package = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
    try:
        with zipfile.ZipFile(package, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('Dockerfile', dockerfile)
            archive.writestr('repro-manifest.json', manifest_bytes)
            archive.writestr(
                'REPRODUCE.md',
                '# 论文复现材料\n\n'
                '脚本及其他工作产出保存在原论文目录。关联资料在 data/ 下，'
                '其 ZIP 路径和 SHA-256 列在 repro-manifest.json。\n\n'
                '构建：docker build -t teamagent-repro .\n\n'
                '构建完成后，按论文或各工作项的 README 指定的命令与参数运行。'
                '镜像默认命令会显示 Python 版本。\n',
            )
            for offset in range(0, len(files), 16):
                for file in repo.delivery_files(files[offset:offset+16]):
                    data = file['content'] or b''
                    if hashlib.sha256(data).hexdigest() != file['sha']:
                        raise LookupError('论文产出文件校验失败')
                    archive.writestr(file['path'], data)
            for asset in manifest['data_assets']:
                digest = hashlib.sha256()
                with open(_blob(asset['sha256']), 'rb') as source, archive.open(asset['path'], 'w') as dest:
                    while chunk := source.read(1024 * 1024):
                        digest.update(chunk)
                        dest.write(chunk)
                if digest.hexdigest() != asset['sha256']:
                    raise LookupError('关联资料校验失败')
        size = package.tell()
        package.seek(0)
        response = send_file(package, mimetype='application/zip', as_attachment=True,
                             download_name=f"paper-{manifest['paper_id']}-repro.zip")
        response.content_length = size
        response.headers['Cache-Control'] = 'no-store'
        return response
    except BaseException:
        package.close()
        raise


@bp.get("/api/papers/<int:pid>/repro-bundle")
@member_required()
def paper_repro_bundle(pid):
    paper = papers._paper(pid)
    if not paper:
        return fail("论文不存在", 404)
    prefix = f'paper/p{pid}/'
    files = [
        file for file in store.rows(
            "SELECT f.path, f.rev, f.sha, f.size FROM files f LEFT JOIN tasks t ON t.id=f.task_id "
            "WHERE f.deleted=0 AND f.path LIKE ? AND (COALESCE(t.review_required,0)=0 OR t.status='done') ORDER BY f.path",
            (prefix + '%',),
        )
        if file['path'].startswith(prefix) and repo.clean_path(file['path']) == file['path']
    ]
    links = paper_work.links(pid)
    assets = _repro_inputs(pid, links)
    requirements_path = prefix + 'requirements.txt'
    requirements_file = next((file for file in files if file['path'] == requirements_path), None)
    try:
        if requirements_file:
            content = repo.delivery_files([requirements_file])[0]['content'] or b''
            dependencies = [
                line.strip() for line in content.decode('utf-8', 'replace').splitlines()
                if line.strip() and not line.strip().startswith('#')
            ]
        else:
            dependencies = []
        docker_lines = ['FROM python:3.12-slim', 'WORKDIR /workspace', 'COPY . /workspace']
        if dependencies:
            docker_lines.append(f'RUN pip install --no-cache-dir -r {requirements_path}')
        docker_lines.append('CMD ["python", "--version"]')
        dockerfile = '\n'.join(docker_lines) + '\n'
        manifest = {
            'schema': 'teamagent.repro/1',
            'paper_id': pid,
            'paper_title': paper['title'],
            'generated_at': time.time(),
            'python_version': '3.12',
            'dependencies': dependencies,
            'code_files': [{'path': f['path'], 'sha256': f['sha'], 'size': f['size']} for f in files],
            'data_assets': assets,
            'provenance_links': [
                {k: link[k] for k in ('id', 'kind', 'ref_id', 'category')} for link in links
            ],
        }
        manifest_bytes = json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode('utf-8')
        digest = hashlib.sha256(manifest_bytes).hexdigest()
        if request.args.get('download') == '1':
            response = _repro_zip(files, manifest, manifest_bytes, dockerfile)
            response.headers['X-TeamAgent-Manifest-SHA256'] = digest
            return response
    except (LookupError, OSError):
        return fail('有论文材料无法读取或已更新，请核对后重新导出', 409)
    return ok(dockerfile=dockerfile, manifest=manifest, manifest_sha256=digest)

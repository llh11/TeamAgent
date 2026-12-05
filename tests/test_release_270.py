"""TeamAgent 2.7.0 CPU reproducible research experiment E2E & negative acceptance tests."""
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import time
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
HUB_DIR = ROOT / "hub"
for p in (str(ROOT), str(HUB_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import app as hub_app
import humans
import paper_package
import paper_repro
import paper_work
import papers
import store


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    storage = tmp_path / "hub_storage"
    storage.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CLOUDPIVOT_STORAGE", str(storage))
    monkeypatch.setattr(store, "STORAGE", str(storage), raising=False)
    monkeypatch.setattr(store, "DB_PATH", str(storage / "hub.sqlite3"), raising=False)
    monkeypatch.setattr(store, "_ready", False, raising=False)
    monkeypatch.setattr(store, "_tenant_ready", set(), raising=False)
    hub_app.app.config["TESTING"] = True
    client = hub_app.app.test_client()

    monkeypatch.setenv("SETUP_KEY", "setup-key-270-strong-secret")
    r = client.post(
        "/api/setup",
        json={
            "setup_key": "setup-key-270-strong-secret",
            "project_name": "2.7.0 科研复现验收项目",
            "relay_url": "https://relay.example.test",
            "relay_secret": "relay-secret-270-strong-key",
            "members": [
                {"name": "课题组长", "role": "admin", "skills": "规划,终审"},
                {"name": "实验员甲", "role": "member", "skills": "实验,写作"},
                {"name": "复跑员乙", "role": "member", "skills": "复现,审核"},
            ],
        },
    )
    assert r.status_code == 200, r.get_data(as_text=True)
    by_name = {m["name"]: m for m in r.get_json()["members"]}
    return {"tmp": tmp_path, "storage": storage, "client": client, "members": by_name}


def _hdr(token):
    return {"Authorization": f"Bearer {token}"}


def _upload_and_submit_package_items(client, pid, token):
    """Upload valid minimal files for all 9 required formal delivery package items."""
    sample_payloads = {
        "paper": ("final.pdf", b"%PDF-1.4\n%TeamAgent 2.7.0\n"),
        "code": ("repo.zip", None),
        "data": ("data_sources.md", b"# Data\nSynthetic x=0..9, y=2x+1\n"),
        "evidence": ("results.json", b'{"n":10,"slope":2.0,"intercept":1.0,"mae":0.0}\n'),
        "citations": ("citations.csv", b"key,verified\nref1,1\n"),
        "agent_log": ("agent.log", b"run ok\n"),
        "reproduce": ("REPRODUCE.md", b"# Reproduce\npython verify_repro.py\n"),
        "division": ("division.md", b"# Division\nAuthor + Agent\n"),
        "slides": ("slides.pdf", b"%PDF-1.4\n%Slides\n"),
    }
    for item_key, (fname, blob) in sample_payloads.items():
        if item_key == "code":
            # Submit repo link for code
            r = client.post(f"/api/papers/{pid}/package", headers=_hdr(token),
                            json={"item": "code", "url": "https://code.example.test/team/repo", "note": "代码仓库"})
            assert r.status_code == 200, r.get_data(as_text=True)
            continue
        up = client.post(
            "/api/assets",
            headers=_hdr(token),
            data={"scope": "project", "folder": f"pkg-{pid}", "file": (io.BytesIO(blob), fname)},
            content_type="multipart/form-data",
        )
        assert up.status_code == 200, up.get_data(as_text=True)
        aid = up.get_json()["assets"][0]["id"]
        sub = client.post(
            f"/api/papers/{pid}/package",
            headers=_hdr(token),
            json={"item": item_key, "asset_id": aid, "note": f"{item_key} v1"},
        )
        assert sub.status_code == 200, sub.get_data(as_text=True)


def test_e2e_cpu_sample_freeze_second_member_repro_and_pilot_events(isolated_env):
    client = isolated_env["client"]
    admin = isolated_env["members"]["课题组长"]
    alice = isolated_env["members"]["实验员甲"]
    bob = isolated_env["members"]["复跑员乙"]

    # 1. 创建论文与章节
    pid = papers.create_paper({"title": "2.7.0 CPU 线性回归复现实验", "goal": "验证第二位成员干净环境复跑", "template": False}, admin["id"])
    sec_r = client.post(
        f"/api/papers/{pid}/sections",
        headers=_hdr(admin["token"]),
        json={"title": "实验与结果", "brief": "线性回归验证", "owner": alice["id"], "reviewer": bob["id"], "mode": "human", "dispatch": False},
    )
    assert sec_r.status_code == 200
    sid = sec_r.get_json()["section_id"]

    # 2. 工作台创建、分工并运行固定 CPU 合成实验（x=0..9, y=2x+1，含子目录 requirements.lock）
    samp = client.post(
        f"/api/papers/{pid}/repro/sample",
        headers=_hdr(admin["token"]),
        json={
            "key": "exp-linear",
            "assignee": alice["id"],
            "sections": [sid],
            "seed": 42,
            "repeats": 2,
            "data_version": "v1.0",
            "run_now": True,
        },
    )
    assert samp.status_code == 200, samp.get_data(as_text=True)
    sd = samp.get_json()
    assert sd["ok"] is True
    assert sd["results"]["n"] == 10
    assert abs(sd["results"]["slope"] - 2.0) <= 1e-8
    assert abs(sd["results"]["intercept"] - 1.0) <= 1e-8
    assert abs(sd["results"]["mae"] - 0.0) <= 1e-8
    paths = {f["path"] for f in sd["files"]}
    assert f"{sd['prefix']}results.json" in paths
    assert f"{sd['prefix']}run.log" in paths
    assert f"{sd['prefix']}figure.svg" in paths
    assert f"{sd['prefix']}requirements.lock" in paths

    # 3. 实验员甲撰写正文（引用结果与图表）、提交审核；复跑员乙批准第 1 版
    assert client.post(f"/api/papers/sections/{sid}/lock", headers=_hdr(alice["token"]), json={}).status_code == 200
    save_r = client.post(
        f"/api/papers/sections/{sid}/save",
        headers=_hdr(alice["token"]),
        json={
            "base_rev": 0,
            "content": (
                f"本实验在合成数据集（x=0..9, y=2x+1）上执行普通最小二乘回归，得到样本数 n=10、斜率 2.0、截距 1.0、平均绝对误差 0.0，"
                f"结果图表见 ![拟合图](repo:{sd['prefix']}figure.svg)，完整数据与日志保存在工作目录中，可供组内成员独立复跑验证。"
            ),
        },
    )
    assert save_r.status_code == 200, save_r.get_data(as_text=True)
    sub_r = client.post(f"/api/papers/sections/{sid}/submit", headers=_hdr(alice["token"]), json={"base_rev": 1, "confirm_ai": True})
    assert sub_r.status_code == 200, sub_r.get_data(as_text=True)
    rev_r = client.post(f"/api/papers/sections/{sid}/review", headers=_hdr(bob["token"]), json={"decision": "approve", "rev": 1, "comment": "核对通过"})
    assert rev_r.status_code == 200, rev_r.get_data(as_text=True)

    # 4. 提交 9 项正式交付材料并执行冻结
    _upload_and_submit_package_items(client, pid, admin["token"])
    frz = client.post(f"/api/papers/{pid}/package/settings", headers=_hdr(admin["token"]), json={"freeze": True})
    assert frz.status_code == 200, frz.get_data(as_text=True)
    snap = frz.get_json()["snapshot"]
    assert snap["schema_version"] == "2.7.0"
    assert snap["repro"]["section_revs"][str(sid)] == 1
    assert snap["repro"]["entrypoint"].endswith("run_experiment.py")
    assert snap["repro"]["dependency_locks"]
    assert snap["repro"]["data_checksums"]
    assert snap["repro"]["results"]["n"] == 10
    assert snap["repro"]["signoffs"]

    # 冻结后状态：材料已冻结=True, 实验可运行=True, 组内复跑通过=False
    st1 = client.get(f"/api/papers/{pid}/repro/status", headers=_hdr(admin["token"])).get_json()
    assert st1["materials_frozen"] is True
    assert st1["experiment_runnable"] is True
    assert st1["internal_repro_passed"] is False

    # 5. 第二位成员（复跑员乙）下载冻结复现包，在干净独立目录中实际执行 verify_repro.py
    dl = client.get(f"/api/papers/{pid}/repro-bundle?download=1", headers=_hdr(bob["token"]))
    assert dl.status_code == 200
    clean_dir = isolated_env["tmp"] / "clean_repro_bob"
    clean_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(dl.data)) as zf:
        assert "verify_repro.py" in zf.namelist()
        assert "repro-manifest.json" in zf.namelist()
        zf.extractall(clean_dir)

    report = paper_repro.verify_repro_dir(clean_dir)
    assert report["ok"] is True, report
    assert report["metrics"]["n"] == 10
    assert abs(report["metrics"]["slope"] - 2.0) <= 1e-8
    assert abs(report["metrics"]["intercept"] - 1.0) <= 1e-8
    assert abs(report["metrics"]["mae"] - 0.0) <= 1e-8
    assert (clean_dir / "_repro_out" / "results.json").is_file()
    assert (clean_dir / "_repro_out" / "run.log").is_file()
    assert (clean_dir / "_repro_out" / "figure.svg").is_file()
    assert (clean_dir / "_repro_out" / "repro-report.json").is_file()

    # 6. 冻结人本人（课题组长）不能替代第二位成员提交组内复跑通过
    self_r = client.post(f"/api/papers/{pid}/repro/runs", headers=_hdr(admin["token"]), json={"kind": "internal_repro", **report})
    assert self_r.status_code == 403

    # 第二位成员（复跑员乙）提交复跑报告 -> 组内复跑通过
    bob_r = client.post(f"/api/papers/{pid}/repro/runs", headers=_hdr(bob["token"]), json={"kind": "internal_repro", **report})
    assert bob_r.status_code == 200, bob_r.get_data(as_text=True)
    st2 = bob_r.get_json()["status"]
    assert st2["materials_frozen"] is True
    assert st2["experiment_runnable"] is True
    assert st2["internal_repro_passed"] is True
    assert st2["stage_label"] == "组内复跑通过"

    # 7. 外部验证记录必须携带实际凭据
    bad_ext = client.post(f"/api/papers/{pid}/repro/runs", headers=_hdr(admin["token"]), json={"kind": "external_verify", "ok": True, "credentials": ""})
    assert bad_ext.status_code == 422
    ok_ext = client.post(
        f"/api/papers/{pid}/repro/runs",
        headers=_hdr(admin["token"]),
        json={"kind": "external_verify", "ok": True, "credentials": "ext-sha256:9f86d081884c7d659a2feaa0c55ad015"},
    )
    assert ok_ext.status_code == 200
    assert len(ok_ext.get_json()["status"]["external_verifications"]) == 1

    # 8. 管理员确认正式验收 -> 写入 pilot.formal_accept
    acc = client.post(f"/api/papers/{pid}/repro/accept", headers=_hdr(admin["token"]), json={"note": "试点正式验收通过"})
    assert acc.status_code == 200, acc.get_data(as_text=True)
    assert acc.get_json()["status"]["formal_accepted"] is True

    # 核对三个试点里程碑审计事件全部落库
    audit_kinds = {
        r["kind"]
        for r in store.rows("SELECT kind FROM audit_log WHERE target=?", (f"paper:{pid}",))
    }
    assert {"pilot.first_run", "pilot.first_repro", "pilot.formal_accept"} <= audit_kinds


def test_negative_failures_revision_resubmit_and_restricted_assets(isolated_env):
    client = isolated_env["client"]
    admin = isolated_env["members"]["课题组长"]
    alice = isolated_env["members"]["实验员甲"]
    bob = isolated_env["members"]["复跑员乙"]

    pid = papers.create_paper({"title": "2.7.0 失败与权限验收论文", "goal": "验证失败反馈、修订重审与受限资料", "template": False}, admin["id"])
    sid = client.post(
        f"/api/papers/{pid}/sections",
        headers=_hdr(admin["token"]),
        json={"title": "方法与复现", "owner": alice["id"], "reviewer": bob["id"], "mode": "human", "dispatch": False},
    ).get_json()["section_id"]
    samp = client.post(
        f"/api/papers/{pid}/repro/sample",
        headers=_hdr(admin["token"]),
        json={"key": "neg-exp", "assignee": alice["id"], "sections": [sid], "run_now": True},
    ).get_json()
    prefix = samp["prefix"]

    # 完成第 1 版定稿并冻结
    client.post(f"/api/papers/sections/{sid}/lock", headers=_hdr(alice["token"]), json={})
    client.post(f"/api/papers/sections/{sid}/save", headers=_hdr(alice["token"]),
                json={"base_rev": 0, "content": "第一版实验方法与结果说明，记录样本数 n=10、斜率 2、截距 1 与误差 0，用于冻结测试。"})
    client.post(f"/api/papers/sections/{sid}/submit", headers=_hdr(alice["token"]), json={"base_rev": 1, "confirm_ai": True})
    client.post(f"/api/papers/sections/{sid}/review", headers=_hdr(bob["token"]), json={"decision": "approve", "rev": 1})
    _upload_and_submit_package_items(client, pid, admin["token"])
    assert client.post(f"/api/papers/{pid}/package/settings", headers=_hdr(admin["token"]), json={"freeze": True}).status_code == 200

    # 下载冻结包作为故障注入基准
    dl = client.get(f"/api/papers/{pid}/repro-bundle?download=1", headers=_hdr(bob["token"]))
    assert dl.status_code == 200

    # 场景 A：数据不匹配（篡改 CSV）
    dir_a = isolated_env["tmp"] / "fail_data_mismatch"
    with zipfile.ZipFile(io.BytesIO(dl.data)) as zf:
        zf.extractall(dir_a)
    (dir_a / prefix / "data" / "linear_sample.csv").write_text("x,y\n0,999\n1,1001\n", encoding="utf-8")
    rep_a = paper_repro.verify_repro_dir(dir_a)
    assert rep_a["ok"] is False
    assert rep_a["reason_code"] == "data_mismatch"
    assert rep_a["next_step"]

    # 场景 B：子目录依赖缺失
    dir_b = isolated_env["tmp"] / "fail_missing_dep"
    with zipfile.ZipFile(io.BytesIO(dl.data)) as zf:
        zf.extractall(dir_b)
    lock_p = dir_b / prefix / "requirements.lock"
    lock_p.write_text(lock_p.read_text(encoding="utf-8") + "nonexistent-pkg-ta270==9.9.9\n", encoding="utf-8")
    # 同步更新 manifest 中该锁文件的 sha，以便测试执行到依赖检查阶段
    mpath = dir_b / "repro-manifest.json"
    mdata = json.loads(mpath.read_text(encoding="utf-8"))
    for cf in mdata["code_files"]:
        if cf["path"] == prefix + "requirements.lock":
            cf["sha256"] = hashlib.sha256(lock_p.read_bytes()).hexdigest()
    mpath.write_text(json.dumps(mdata, ensure_ascii=False), encoding="utf-8")
    rep_b = paper_repro.verify_repro_dir(dir_b)
    assert rep_b["ok"] is False
    assert rep_b["reason_code"] == "missing_dependency"
    assert any("nonexistent-pkg-ta270" in d for d in rep_b.get("missing_dependencies") or [])

    # 场景 C：结果超出容差（slope 偏差 > 1e-8）
    dir_c = isolated_env["tmp"] / "fail_tolerance"
    with zipfile.ZipFile(io.BytesIO(dl.data)) as zf:
        zf.extractall(dir_c)
    mpath_c = dir_c / "repro-manifest.json"
    mdata_c = json.loads(mpath_c.read_text(encoding="utf-8"))
    mdata_c["experiment"]["metrics"]["slope"]["expected"] = 2.0001
    mpath_c.write_text(json.dumps(mdata_c, ensure_ascii=False), encoding="utf-8")
    rep_c = paper_repro.verify_repro_dir(dir_c)
    assert rep_c["ok"] is False
    assert rep_c["reason_code"] == "tolerance_exceeded"
    assert rep_c["metrics_check"]["slope"]["passed"] is False

    # 场景 D：修订后重新送审与重新冻结（v1 -> v2）
    assert client.post(f"/api/papers/sections/{sid}/reopen", headers=_hdr(admin["token"]), json={"reason": "补充误差分析"}).status_code == 200
    client.post(f"/api/papers/sections/{sid}/lock", headers=_hdr(alice["token"]), json={})
    assert client.post(
        f"/api/papers/sections/{sid}/save",
        headers=_hdr(alice["token"]),
        json={"base_rev": 1, "content": "第二版实验方法与结果说明，详细补充了样本数精确相等校验（n=10）、斜率与截距的浮点绝对误差容差（不超过 1e-8）以及干净环境复跑校验步骤，供组内第二位成员核对并重新冻结交付包。"},
    ).status_code == 200
    st_stale = client.get(f"/api/papers/{pid}/repro/status", headers=_hdr(admin["token"])).get_json()
    assert st_stale["stale_snapshot"] is True
    assert st_stale["materials_frozen"] is False
    assert st_stale["internal_repro_passed"] is False

    # 重新送审、重新批准并重新冻结生成 v2 快照
    sub2 = client.post(f"/api/papers/sections/{sid}/submit", headers=_hdr(alice["token"]), json={"base_rev": 2, "confirm_ai": True})
    assert sub2.status_code == 200, sub2.get_data(as_text=True)
    assert client.post(f"/api/papers/sections/{sid}/review", headers=_hdr(bob["token"]), json={"decision": "approve", "rev": 2}).status_code == 200
    frz2 = client.post(f"/api/papers/{pid}/package/settings", headers=_hdr(admin["token"]), json={"freeze": True, "re_freeze": True})
    assert frz2.status_code == 200, frz2.get_data(as_text=True)
    assert frz2.get_json()["snapshot_version"] == 2

    # 场景 E：受限资料权限验证（未授权成员不能下载受限资料或含受限资料的复现包）
    up_res = client.post(
        "/api/assets",
        headers=_hdr(admin["token"]),
        data={"scope": "project", "folder": "private-data", "tags": "restricted", "file": (io.BytesIO(b"secret,1\n"), "restricted_raw.csv")},
        content_type="multipart/form-data",
    )
    assert up_res.status_code == 200
    restricted_aid = up_res.get_json()["assets"][0]["id"]
    # 关联到章节材料
    store.run("UPDATE paper_sections SET materials=? WHERE id=?", (json.dumps([restricted_aid]), sid))

    # 未授权的复跑员乙被 403 拒绝（直接下载、文本预览与复现包导出均受保护）
    assert client.get(f"/api/assets/{restricted_aid}/file", headers=_hdr(bob["token"])).status_code == 403
    assert client.get(f"/api/assets/{restricted_aid}/text", headers=_hdr(bob["token"])).status_code == 403
    dl_denied = client.get(f"/api/papers/{pid}/repro-bundle?download=1", headers=_hdr(bob["token"]))
    assert dl_denied.status_code == 403
    assert dl_denied.get_json().get("next_step")

    # 管理员（上传者）仍可正常访问
    assert client.get(f"/api/assets/{restricted_aid}/file", headers=_hdr(admin["token"])).status_code == 200
    assert client.get(f"/api/papers/{pid}/repro-bundle?download=1", headers=_hdr(admin["token"])).status_code == 200

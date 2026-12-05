"""TeamAgent 2.8.0 pilot measurement, hand-calculable synthetic metrics, permissions & export tests."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HUB_DIR = ROOT / "hub"
for p in (str(ROOT), str(HUB_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import app as hub_app
import pilot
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

    monkeypatch.setenv("SETUP_KEY", "setup-key-280-strong-secret")
    r = client.post(
        "/api/setup",
        json={
            "setup_key": "setup-key-280-strong-secret",
            "project_name": "2.8.0 试点测量项目",
            "relay_url": "https://relay.example.test",
            "relay_secret": "relay-secret-280-strong-key",
            "members": [
                {"name": "试点负责人", "role": "admin", "skills": "评估,管理"},
                {"name": "成员甲", "role": "member", "skills": "实验,开发"},
            ],
        },
    )
    assert r.status_code == 200, r.get_data(as_text=True)
    by_name = {m["name"]: m for m in r.get_json()["members"]}
    return {"tmp": tmp_path, "client": client, "members": by_name}


def _hdr(token):
    return {"Authorization": f"Bearer {token}"}


def test_hand_calculable_synthetic_metrics_and_denominator_rules(isolated_env):
    client = isolated_env["client"]
    admin = isolated_env["members"]["试点负责人"]

    seed_r = client.post("/api/pilot/seed-synthetic", headers=_hdr(admin["token"]), json={})
    assert seed_r.status_code == 200, seed_r.get_data(as_text=True)
    assert seed_r.get_json()["inserted"] == 9

    # 默认正式视图不混入 synthetic_demo；显式切换 ?source=synthetic_demo 进行统计口径验算
    formal = client.get("/api/pilot/metrics", headers=_hdr(admin["token"])).get_json()["report"]
    assert formal["view_mode"] == "real_pilot"
    assert formal["teamagent"]["qualified_deliveries"] == 0
    assert formal["comparison"]["expand_recommended"] is False
    assert "样本不足" in formal["comparison"]["expand_decision"]

    rep = client.get("/api/pilot/metrics?source=synthetic_demo", headers=_hdr(admin["token"])).get_json()["report"]
    ba = rep["baseline"]
    ta = rep["teamagent"]
    cmp = rep["comparison"]
    cov = rep["coverage"]

    # 覆盖范围明确区分演练样例与真实试点
    assert cov["real_pilot_records"] == 0
    assert cov["synthetic_demo_records"] == 9
    assert "待收集" in cov["real_pilot_status"]
    assert cov["sample_sufficient"] is False  # baseline 仅 3 条 < min_sample_per_arm(20)

    # 去重规则：重复投递 syn-t1 丢弃 1 条，TeamAgent 有效 5 条（4 合格 + 1 失败）
    assert ta["total_records_raw"] == 6
    assert ta["duplicates_dropped"] == 1
    assert ta["total_records_deduped"] == 5
    assert ta["qualified_deliveries"] == 4
    assert ta["failed_attempts"] == 1

    # 主指标：2026-W49 每周独立完成 >=1 次可复核交付团队数 = 2（res-group-A, dev-team-C；res-group-B 失败不计入）
    assert ta["weekly_independent_teams"]["value"] == 2
    assert ta["weekly_independent_teams"]["by_week"] == {"2026-W49": 2}
    assert ta["weekly_independent_teams"]["teams_with_second_delivery"] == ["dev-team-C", "res-group-A"]
    assert ta["weekly_independent_teams"]["expand_recommended"] is False  # 合成演练不输出正式扩大建议

    # 首次通过率：3 / 5 = 0.6（失败样本与返工样本均计入分母）
    assert ta["first_pass_rate"]["numerator"] == 3
    assert ta["first_pass_rate"]["denominator"] == 5
    assert ta["first_pass_rate"]["value"] == 0.6

    # 确认到人审通过时间：baseline 10.0h vs teamagent (6+6+8+4)/4 = 6.0h -> 改善 40.0%
    assert ba["confirm_to_approve_hours"]["mean"] == 10.0
    assert ta["confirm_to_approve_hours"]["mean"] == 6.0
    # 样本不足（每组 < 20）：只给原始均值，不给改善百分比和达标判断
    assert cmp["cycle_improvement_pct"] is None
    assert cmp["cycle_target_met"] is False

    # 14 天内返工率：1 / 4 = 0.25
    assert ta["rework_14d_rate"]["numerator"] == 1
    assert ta["rework_14d_rate"]["denominator"] == 4
    assert ta["rework_14d_rate"]["value"] == 0.25

    # 科研复跑通过数：2 / 3
    assert ta["research_repro_passed"]["value"] == 2
    assert ta["research_repro_passed"]["numerator"] == 2
    assert ta["research_repro_passed"]["denominator"] == 3

    # 每份合格成果总成本：baseline 510.0 vs teamagent (140+140+75+205+80)/4 = 160.0（含失败样本 75 元）-> 降低 68.63%
    assert ba["cost_per_qualified_cny"]["value"] == 510.0
    assert ta["cost_per_qualified_cny"]["numerator"] == 640.0
    assert ta["cost_per_qualified_cny"]["denominator"] == 4
    assert ta["cost_per_qualified_cny"]["value"] == 160.0
    assert cmp["unit_cost_reduction_pct"] is None
    assert cmp["unit_cost_target_met"] is False
    assert rep["by_slice"] == []
    assert "样本不足，不给出结论" in cov["conclusion_scope"]


def test_permissions_authorization_missing_state_targets_and_exports(isolated_env):
    client = isolated_env["client"]
    admin = isolated_env["members"]["试点负责人"]
    alice = isolated_env["members"]["成员甲"]

    # 未声明数据授权（authorized != true）的真实试点记录被 403 拒绝
    unauth = client.post(
        "/api/pilot/records",
        headers=_hdr(alice["token"]),
        json={"source": "real_pilot", "track": "dev", "arm": "teamagent", "qualified": True},
    )
    assert unauth.status_code == 403

    # 携带 authorized=True 且保留缺失字段（不伪造 0）
    ok_rec = client.post(
        "/api/pilot/records",
        headers=_hdr(alice["token"]),
        json={
            "source": "real_pilot", "authorized": True, "team_label": "real-team-1",
            "track": "research", "arm": "teamagent", "task_type": "cpu_experiment",
            "qualified": True, "first_pass": None, "rework_within_14d": None,
            "model_cost_cny": None, "compute_cost_cny": None,
        },
    )
    assert ok_rec.status_code == 200
    m = client.get("/api/pilot/metrics?source=real_pilot", headers=_hdr(alice["token"])).get_json()["report"]
    assert m["coverage"]["real_pilot_records"] == 1
    assert m["teamagent"]["first_pass_rate"]["missing_count"] == 1
    assert m["teamagent"]["rework_14d_rate"]["missing_count"] == 1
    assert m["teamagent"]["confirm_to_approve_hours"]["missing_count"] == 1
    assert m["teamagent"]["cost_per_qualified_cny"]["missing_count"] == 1

    # 普通成员不可调整目标或全量导出（403）
    assert client.post("/api/pilot/targets", headers=_hdr(alice["token"]), json={"cycle_improvement_target_pct": 25}).status_code == 403
    assert client.get("/api/pilot/export", headers=_hdr(alice["token"])).status_code == 403

    # 管理员可调整目标并导出 JSON / CSV / MD
    t_r = client.post("/api/pilot/targets", headers=_hdr(admin["token"]), json={"cycle_improvement_target_pct": 25, "unit_cost_reduction_target_pct": 18})
    assert t_r.status_code == 200 and t_r.get_json()["targets"]["cycle_improvement_target_pct"] == 25.0

    assert client.get("/api/pilot/export?fmt=json", headers=_hdr(admin["token"])).status_code == 200
    csv_r = client.get("/api/pilot/export?fmt=csv", headers=_hdr(admin["token"]))
    assert csv_r.status_code == 200 and "team_label,track,arm" in csv_r.get_data(as_text=True)
    md_r = client.get("/api/pilot/export?fmt=md", headers=_hdr(admin["token"]))
    assert md_r.status_code == 200 and "试点对照报告" in md_r.get_data(as_text=True)

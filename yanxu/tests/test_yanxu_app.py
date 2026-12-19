"""研序独立应用集成测试：宣传站 + 科研工作台 + 协作空间（SQLite 本地验收模式）。"""
import uuid

import pytest

import app as hub


@pytest.fixture(scope="module")
def client():
    hub.app.config["TESTING"] = True
    return hub.app.test_client()


def test_promo_workspace_and_workbench_pages_are_served(client):
    home = client.get("/")
    assert home.status_code == 200
    html = home.get_data(as_text=True)
    assert "研序" in html and "/assets/index-" in html
    app_page = client.get("/app")
    assert app_page.status_code == 200 and "研序" in app_page.get_data(as_text=True)
    wb = client.get("/research-b")
    assert wb.status_code == 200 and "研序 · 科研工作台" in wb.get_data(as_text=True)
    # 宣传站全部路由（BrowserRouter）都回到 SPA 入口，由前端路由接管
    for path in ("/demo", "/architecture", "/card", "/showcase", "/showcase/b05-curve-extractor", "/lab"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert "/assets/index-" in r.get_data(as_text=True), path


def test_no_external_redirect_from_research_host(client):
    r = client.get("/research-b", headers={"Host": "research.teamagents.top"})
    assert r.status_code == 200 and r.headers.get("Location") is None
    r2 = client.get("/api/research-b/status", headers={"Host": "research.teamagents.top"})
    assert r2.status_code == 200 and r2.get_json()["ok"] is True
    r3 = client.get("/api/surface", headers={"Host": "research.teamagents.top"})
    assert r3.get_json()["brand"] == "研序"


def test_surface_describes_independent_yanxu(client):
    j = client.get("/api/surface").get_json()
    assert j["brand"] == "研序" and j["default_project_kind"] == "research"
    assert "research.teamagents.top" in j["domains"]["unified"]
    assert "www.teamagents.top" not in str(j["domains"])


def test_register_team_research_project_papers_and_ref_bridge(client):
    suffix = uuid.uuid4().hex[:8]
    r = client.post("/api/accounts/register", json={"agree": True, "username": f"yx{suffix}", "name": "研序验收", "password": "yanxu-local-test-2026"})
    assert r.status_code == 200, r.get_json()
    me = client.get("/api/accounts/me").get_json()
    assert me["ok"] and me["account"]["username"] == f"yx{suffix}"
    team = client.post("/api/accounts/teams", json={"name": f"研序团队{suffix}"}).get_json()
    assert team["ok"] and team["token"]
    hdr = {"Authorization": "Bearer " + team["token"]}
    proj = client.post("/api/projects", headers=hdr, json={"name": "科研验收项目", "kind": "research", "brief": "验证科研工作区"}).get_json()
    assert proj["ok"] and proj["kind"] == "research" and proj["paper_id"]
    pid = proj["project_id"]
    ph = {**hdr, "X-Project-ID": pid}
    papers = client.get("/api/papers", headers=ph)
    assert papers.status_code == 200, papers.get_json()
    pj = papers.get_json()
    assert pj["ok"] and pj["papers"], pj
    paper_id = pj["papers"][0]["id"]
    # 科研工作台 B02 的 BibTeX 可以直接写入论文工作区文献库（复用 TeamAgent 文献库能力）
    ref = client.post(f"/api/papers/{paper_id}/refs", headers=ph, json={
        "title": "Attention Is All You Need", "authors": "Vaswani, Ashish and Shazeer, Noam",
        "year": "2017", "venue": "arXiv", "doi": "10.48550/arXiv.1706.03762",
    })
    assert ref.status_code == 200, ref.get_json()
    assert ref.get_json()["ok"] and ref.get_json()["added"]
    detail = client.get(f"/api/papers/{paper_id}", headers=ph)
    assert detail.status_code == 200 and detail.get_json()["ok"]


def test_personal_records_follow_logged_in_account(client):
    suffix = uuid.uuid4().hex[:8]
    r = client.post("/api/accounts/register", json={"agree": True, "username": f"rec{suffix}", "name": "记录验收", "password": "yanxu-local-test-2026"})
    assert r.status_code == 200
    saved = client.post("/api/research-b/me/records", json={"title": "登录后的记录", "scene": "workflow", "summary": {"alpha": 0.77}}).get_json()
    assert saved["ok"]
    listed = client.get("/api/research-b/me/records").get_json()
    assert listed["owner"].startswith("member-") and any(x["title"] == "登录后的记录" for x in listed["records"])


def test_team_hub_reads_real_collab_db_and_workbench_has_new_panels(client):
    r = client.get("/api/research-b/team-hub")
    j = r.get_json()
    assert r.status_code == 200 and j["ok"] and j["source"] == "collab_db"
    assert {"team_name", "members", "tasks", "papers", "stats"} <= set(j)
    html = client.get("/research-b").get_data(as_text=True)
    for needle in ("曲线寻峰与回归核对（B05）", "团队协同面板（真实协作数据库）", "workspace-chip", "服务端云模型适配器"):
        assert needle in html
    js = client.get("/s/research-b.js").get_data(as_text=True)
    for needle in ("/api/research-b/run/curve", "/api/research-b/team-hub", "/api/research-b/ai/chat", "workspace-toggle"):
        assert needle in js


def test_app_shell_uses_cache_busted_desk_assets_and_no_legacy_redirect(client):
    html = client.get("/app").get_data(as_text=True)
    assert "core-56df998e05fa.js?v=" in html and "www.teamagents.top" not in html
    head = client.get("/s/app.js").get_data(as_text=True)
    assert "www.teamagents.top" not in head
    assert "X-研序" not in client.get("/s/v4/desk16/core-56df998e05fa.js").get_data(as_text=True)

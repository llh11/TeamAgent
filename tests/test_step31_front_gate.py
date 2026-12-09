"""第 31 步补充：研发项目前端不发论文请求（模块加载无请求，论文视图按项目类型挂载）。"""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]


def test_v4_module_has_no_request_on_load():
    src = (ROOT / 'hub/web/v4/workspaces.js').read_text(encoding='utf-8')
    assert 'fetch(' not in src and 'XMLHttpRequest' not in src


def test_paper_views_gated_by_project_kind():
    web = (ROOT / 'hub/web/papers.js').read_text(encoding='utf-8')
    assert "isOpen: () => PROJECT_KIND === 'research'" in web
    assert "if (PROJECT_KIND !== 'research' || !TOKEN) return;" in web
    studio = (ROOT / 'client/studio/team.js').read_text(encoding='utf-8')
    assert "teamData?.project_state?.kind!=='research')return paperView" in studio
    assert "teamData.project_state?.kind==='research'){paperView.tick();loadPaperBoard();}" in studio

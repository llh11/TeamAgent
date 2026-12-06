"""样式底座统计（第 25 步）：每个 CSS 源文件的大小与 !important 数量。

用法：
  python scripts/css_stats.py                 # 打印统计表
  python scripts/css_stats.py --json          # 输出 JSON（汇报“改动前后”对比用）
  python scripts/css_stats.py --baseline      # 重写 tests/css_important_baseline.json（只在有意减少 !important 后运行）
!important 检查规则（tests/test_css_lint.cjs）：同一行带有 `/* important: 理由 */` 注释的不计入；
其余数量不能超过基线，即新增的 !important 必须写明理由。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILT = {"app-bundle.css", "features-bundle.css"}          # 构建产物，由源文件拼接
MIRRORS = {"paper-views.css", "human-views.css", "issue-views.css", "orchestration-views.css", "chat-markdown.css",
           "two-surface.css", "minimal.css"}               # hub/web 中由 shared/ 镜像生成的副本
IMPORTANT = re.compile(r"!important")
REASON = re.compile(r"/\*\s*important:")


def sources():
    out = []
    for folder in ("hub/web", "shared", "client/studio"):
        for p in sorted((ROOT / folder).glob("*.css")):
            if folder == "hub/web" and (p.name in BUILT or p.name in MIRRORS):
                continue
            out.append(p)
    return out


def stats(path):
    text = path.read_text(encoding="utf-8")
    total = len(IMPORTANT.findall(text))
    unexplained = sum(len(IMPORTANT.findall(line)) for line in text.splitlines() if not REASON.search(line))
    return {"bytes": len(text.encode("utf-8")), "important": total, "unexplained": unexplained}


def main(argv):
    table = {p.relative_to(ROOT).as_posix(): stats(p) for p in sources()}
    totals = {k: sum(v[k] for v in table.values()) for k in ("bytes", "important", "unexplained")}
    if "--baseline" in argv:
        (ROOT / "tests/css_important_baseline.json").write_text(
            json.dumps({k: v["unexplained"] for k, v in table.items()}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if "--json" in argv:
        print(json.dumps({"files": table, "total": totals}, ensure_ascii=False, indent=2))
        return
    for name, v in table.items():
        print(f"{name:42} {v['bytes']:>8} B {v['important']:>5} !important")
    print(f"{'合计':40} {totals['bytes']:>8} B {totals['important']:>5} !important（未注明理由 {totals['unexplained']}）")


if __name__ == "__main__":
    main(sys.argv[1:])

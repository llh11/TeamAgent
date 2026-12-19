# cite_verify_lib

轻量级 Python 文献引用核验工具库（v1.0.0）。通过 Crossref、OpenAlex、arXiv 公开元数据接口与本地锚点白名单进行严格交叉验证，输出零幻觉核验报告与 BibTeX。

## 核心铁律

查不到权威记录的条目绝不补全、不猜测，一律标记为 `UNVERIFIED`。只为 `VERIFIED` 条目生成 BibTeX。

## 安装

```bash
pip install -r requirements.txt
```

运行时无第三方依赖，仅使用 Python 标准库。

## 使用

```python
from cite_verify_lib import verify_citations

result = verify_citations(
    [{"cite_key": "vaswani2017", "title": "Attention Is All You Need", "arxiv_id": "1706.03762", "year": 2017}],
    local_anchors=[{"cite_key": "vaswani2017"}],
)
```

CLI：

```bash
python -m cite_verify_lib --input refs.json --out verified.json
```

可选参数：`--local-anchors anchors.json`、`--offline`、`--cache cache.json`。

## 核验优先级

1. `doi` → Crossref 精确查询；
2. `arxiv_id` → arXiv API 查询；
3. 否则按标题查 OpenAlex + Crossref，标题相似度 ≥ 0.85 且年份差 ≤ 1 判 `VERIFIED`，字段冲突判 `MISMATCH`，无命中/超时判 `UNVERIFIED`。

## 测试

在 `cite_verify_lib` 的父目录（本仓库根目录）运行：

```bash
python -m unittest cite_verify_lib.tests.test_cite_verify -v
```

或

```bash
python -m pytest cite_verify_lib/tests -q
```

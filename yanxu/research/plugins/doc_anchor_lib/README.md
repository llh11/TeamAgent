# doc_anchor_lib

HackFlows 2026 B 组科研赛道 P1：多文献解析与段落锚点库（v1.0.0）。

## 功能

- 解析目录下 `.pdf/.md/.txt` 文献；
- PDF 优先用 `pymupdf(fitz)`，备选 `pdfplumber` 提取正文与表格；损坏 PDF 或纯扫描图不崩溃，标记 `parse_status="partial_or_scanned"` 并写入 `warnings`；
- 段落锚点严格为 `{doc_id}_p{page}_c{seq:02d}`；
- 超过 `max_tokens` 时输出 `budget_plan`，优先保留 Abstract/Method/Results/Conclusion 与数值表；
- 返回统一信封，含 `doc_count`、`total_tokens_est`、`within_budget`、`docs`、`chunks`、`extracted_refs`、`budget_plan`。

## 安装

```bash
pip install -r requirements.txt
```

## 使用

```python
from doc_anchor_lib import parse_corpus

result = parse_corpus("./docs", max_tokens=800000)
```

CLI：

```bash
python -m doc_anchor_lib --input ./docs --out anchors.json --max-tokens 800000
```

## 测试

```bash
python -m pytest doc_anchor_lib/tests -q
```

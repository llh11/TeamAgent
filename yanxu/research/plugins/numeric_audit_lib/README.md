# numeric_audit_lib

**Version 1.0.0** · Pure deterministic Python · No LLM / network / third-party runtime dependencies.

`numeric_audit_lib` performs five deterministic statistical self-consistency checks on
paper paragraphs and tables, binds every finding to the original `anchor_id`, and enforces
a one-vote-veto **neutral wording gate** on all emitted notes and reviewer drafts.

## Install & test

```bash
pip install -r requirements.txt
python -m pytest tests -q
```

No installation is required to use the library: keep the `numeric_audit_lib/` folder on
`PYTHONPATH` (or run from its parent directory).

## Public API

```python
from numeric_audit_lib import audit_document, enforce_neutrality, scan_forbidden

report = audit_document(chunks, draft_findings=None)
gate = enforce_neutrality("该论文存在明显造假与学术不端嫌疑，p值与样本量涉嫌篡改和伪造。")
```

### `audit_document(chunks, draft_findings=None) -> dict`

`chunks` is a list of paragraph / table dicts. Recognised keys (aliases in parentheses):

| Field | Meaning |
| --- | --- |
| `anchor_id` (`id`, `chunk_id`, `anchor`) | Original anchor bound to every check. Auto-derived if absent. |
| `text` (`content`, `paragraph`, `raw`, `sentence`) | Paragraph or table text. |
| `kind` (`type`, `chunk_type`) | `"text"` (default) or `"table"`. Pipe rows (`\| a \| b \|`) are auto-detected as tables. |
| `table` (`rows`, `cells`) | Optional list-of-rows table payload. |
| `doc_id`, `page`, `seq` | Optional metadata used to derive `{doc_id}_p{page}_c{seq:02d}` anchors. |

`draft_findings` accepts strings or dicts (any of `text`, `note`, `comment`, `claim`,
`message`, `finding`, `summary`, `description`, `content`). Every string field is neutralised
and returned with `text`, `neutralized_text`, `rewrites`, `forbidden_hits_before`,
`forbidden_hits_after == 0`, `neutrality_passed == True`. Original accusatory wording is
never echoed back: `rewrites` records only an opaque rule `code`, the neutral `replacement`
and a `count`, so the whole report can be serialised and re-scanned with zero hits.

Returned report (deterministic — no timestamps, no timing fields):

```json
{
  "ok": true,
  "tool": "numeric_audit_lib",
  "version": "1.0.0",
  "deterministic": true,
  "rules": ["sample_size_sum", "percentage_closure", "grim_consistency", "pvalue_range", "cross_table_text_mismatch"],
  "checks": [
    {
      "check_id": "CHK_01",
      "rule": "sample_size_sum",
      "anchor_id": "D01_p1_c02",
      "status": "flagged",
      "severity": "high",
      "observed": "sum([62, 49]) = 111",
      "expected": "分组样本量之和 = 100",
      "neutral_note": "锚点 D01_p1_c02 中各分组样本量合计（111）与总样本量 N=100 存在差异（差值 11），建议核对……",
      "neutrality_passed": true,
      "neutrality_hits_after": 0
    }
  ],
  "draft_findings": [],
  "neutralized_review": {"cleaned_text": "", "rewrites": [], "forbidden_hits_before": 0, "forbidden_hits_after": 0, "neutrality_passed": true},
  "neutrality_gate": {"passed": true, "forbidden_hits_after": 0},
  "summary": {
    "total_checks": 7,
    "flagged_count": 6,
    "passed_count": 1,
    "high_severity_count": 5,
    "medium_severity_count": 1,
    "rule_counts": {"...": {"total": 1, "flagged": 1, "passed": 0}},
    "anchors_with_findings": ["D01_p1_c01", "..."],
    "forbidden_hits_after": 0,
    "neutrality_passed": true
  }
}
```

### CLI

```bash
python -m numeric_audit_lib --input chunks.json --out audit.json
python -m numeric_audit_lib --input chunks.json --out audit.json --draft draft.txt
```

Input JSON may be a bare list of chunks or an object `{"chunks": [...], "draft_findings": [...]}`
(`draft_comment` / `draft` are accepted aliases). `--input -` reads stdin. The CLI prints a
one-line JSON summary and exits `0` on success.

## The five deterministic checks

| Rule | What it checks | Flag condition | Severity |
| --- | --- | --- | --- |
| `sample_size_sum` | Sum of group sample sizes (`Group A (n=62)`, `实验组 62 例`, …) vs `Total N` / `总样本量` | `sum(groups) != total N` | high |
| `percentage_closure` | Sum of mutually exclusive percentages in a distribution sentence | `abs(sum - 100) > 1.5` (tolerance ±1.5%) | high |
| `grim_consistency` | GRIM test for integer `N <= 100` and two-decimal mean | no integer total score `k` satisfies `round(k/N, 2) == mean` | high |
| `pvalue_range` | `p` in `[0, 1]`; `p > 0.05` must not be described as significant | `p < 0` or `p > 1`, or `p > 0.05` + un-negated significance claim | high |
| `cross_table_text_mismatch` | Same metric (F1, Accuracy, AUC, 准确率, …) in text vs table chunks | distinct values across text and table sources (percent / fraction normalised) | medium |

Notes:

- Percentage checks ignore metric percentages (`accuracy 91.0%`, `召回率`, `提升` …), skip
  change-over-time statements (`rose from 40% to 55%`, `同比/环比增长` …), and otherwise
  closure-check any sentence carrying two or more candidate shares (whether or not it uses
  explicit distribution wording such as `占比` / `accounted for`).
- GRIM uses exact `Decimal` half-up rounding; `nearest_valid_mean` reports the closest legal
  two-decimal mean (e.g. `N=23, M=3.45` → `3.43`).
- `p > 0.05` claims are negation-aware: `无显著差异`, `not significant`, `no significant
  difference`, `non-significant` are not treated as significance claims.
- Table sources are table chunks (`kind="table"`, `table=[...]`) or pipe rows `| F1 | 0.88 |`
  embedded in text. Cross-table findings are anchored at the prose chunk; `table_anchor_ids`
  records the table anchor(s).

## Neutral wording gate — `enforce_neutrality(text) -> dict`

- Rewrites **all** required Chinese and English subjective / accusatory terms:
  造假、伪造、篡改、学术不端、抄袭、剽窃、欺诈、蓄意编造、铁证如山、恶意捏造、作弊,
  `fabrication`, `falsification`, `plagiarism`, `fraud`, `cheating`,
  `deliberate manipulation`, `academic misconduct` — plus common inflections and compounds
  (e.g. 数据造假、学术腐败、弄虚作假、fabricated、fraudulent、p-hacking、research misconduct).
- Zero-width obfuscation (`造\u200b假`) is detected and rewritten.
- Performs a mandatory second scan and **asserts** `forbidden_hits_after == 0` and
  `neutrality_passed is True` before returning.
- Returns `cleaned_text` (= `neutralized_text`), `rewrites`, `forbidden_hits_before`,
  `forbidden_hits_after`, `neutrality_passed`, `hits_before`, `hits_after`, `terms_checked`,
  `changed`. Rewrite / hit records are sanitised (opaque `code` + neutral `replacement` +
  offsets), never echoing the original forbidden wording.
- `audit_document` passes **every** generated `neutral_note` through `enforce_neutrality`,
  stores the rewritten text, re-scans it, and refuses to emit a report if any note fails.

## Determinism

No randomness, no timestamps, no LLM calls, no network access. The same input always produces
byte-identical JSON (`json.dumps(..., ensure_ascii=False, sort_keys=True)`).

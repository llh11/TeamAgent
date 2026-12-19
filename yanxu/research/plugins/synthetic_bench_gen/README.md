# synthetic_bench_gen

**Version 1.0.0** · Pure deterministic Python · Zero runtime dependencies · No copyright risk.

Generates a reproducible blind benchmark pack for auditing numeric-reporting tools. All
papers, names, phone numbers, hospitals and statistics are synthetic; no copyrighted text and
no real personal data are included. The only real identifier is the public DOI of the cited
arXiv paper in the clean sample.

## Usage

A pre-generated copy of the pack is bundled at `synthetic_bench_gen/bench_data/` for immediate
use (byte-identical to running the CLI). Regenerate it any time with:

```bash
python -m synthetic_bench_gen --out-dir bench_data/
```

or from Python:

```python
from synthetic_bench_gen import generate_bench
manifest = generate_bench("bench_data")
```

## Output files

| File | Description |
| --- | --- |
| `clean_paper.pdf` | 2-page synthetic paper with a **fully self-consistent** statistics table and the real DOI `10.48550/arXiv.1706.03762`. Audits to 0 findings (7 passed checks). |
| `trapped_paper.pdf` | 2-page synthetic stress-test paper with planted inconsistencies + fake DOI `10.9999/fake.2026.0001`. Audits to 6 flagged findings across all 5 rule classes. |
| `clean_paper.chunks.json` | Anchored chunks (`D01_p{page}_c{seq:02d}`) matching the clean PDF paragraphs/tables. |
| `trapped_paper.chunks.json` | Anchored chunks (`D02_p{page}_c{seq:02d}`) matching the trapped PDF paragraphs/tables. |
| `ground_truth.json` | Expected findings (rule, anchor_id, page, snippet, severity), expected passed checks, DOI validity, dataset metadata, neutrality probe, SHA-256 checksums. |
| `private_dataset.csv` | 20 synthetic rows: fictional names, phone numbers (`1380000XXXX`), hospitals, demographics and hyperparameters/metrics. |
| `README.md` | Short usage note for the generated folder. |

### Planted traps in `trapped_paper.pdf`

| # | Rule | Anchor block | Evidence |
| --- | --- | --- | --- |
| 1 | `sample_size_sum` | `sample_size` | `Total N=100, Group A (n=62), Group B (n=49)` → 111 ≠ 100 |
| 2 | `percentage_closure` | `percentage` | `63.0% + 49.0% = 112.0%` (deviation 12.0 > 1.5) |
| 3 | `grim_consistency` | `grim` | `N = 23, M = 3.45` → no integer sum; nearest valid mean 3.43 |
| 4 | `pvalue_range` | `pvalue_range` | `p = 1.25` outside `[0, 1]` |
| 5 | `pvalue_range` | `pvalue_claim` | `significant (p = 0.08)` → p > 0.05 with significance claim |
| 6 | `cross_table_text_mismatch` | `metrics_text` | text `F1 = 0.81` vs table `| F1 | 0.88 |` |
| — | `cross_table_text_mismatch` (passed) | `metrics_text` | `Accuracy 91.0%` == table `0.91` |

The fake DOI `10.9999/fake.2026.0001` is not a numeric-audit finding; it is recorded under
`files.trapped_paper.pdf.doi` and `fake_doi` in `ground_truth.json` for citation-verification
(B02) integration.

### `private_dataset.csv` columns

`patient_id, name, phone, hospital, age, sex, learning_rate, batch_size, epochs, dropout, f1_score, auc`

- 20 rows, UTF-8 without BOM, deterministic values.
- Direct identifiers (synthetic): `name`, `phone`, `hospital`.
- Hyperparameters: `learning_rate`, `batch_size`, `epochs`, `dropout`.
- Metrics: `f1_score`, `auc`.

## PDF generation

`pdf_writer.py` is a minimal, dependency-free PDF 1.4 writer using Base-14 fonts
(Helvetica / Helvetica-Bold / Courier). Metadata dates are fixed, so regeneration is
byte-for-byte deterministic. Tables are rendered with pipe delimiters (`| Metric | Value |`) so
text extraction by pypdf / PyMuPDF / pdfplumber preserves table structure and the audit library
can detect table-vs-text conflicts even when the PDF is parsed by an external tool.

## Testing

```bash
pip install -r requirements.txt
python -m pytest tests -q
```

When `numeric_audit_lib` is available on `PYTHONPATH` (e.g. both packages are unpacked in the
same directory), the tests also run the full cross-package integration: clean PDF → 0 findings,
trapped PDF → exact match with `ground_truth.json`, and external line-by-line PDF extraction →
same 6 findings. Without `numeric_audit_lib`, those tests are skipped automatically.

"""Synthetic, copyright-free benchmark content for synthetic_bench_gen.

Every document, name, phone number, hospital and statistic in this module is
fictional and deterministically generated.  No real personal data and no
copyrighted text are included.  The only real identifier is the public DOI
of the cited arXiv paper in the clean sample (10.48550/arXiv.1706.03762).
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "CLEAN_PAPER",
    "TRAPPED_PAPER",
    "PRIVATE_DATASET_COLUMNS",
    "PRIVATE_DATASET_ROWS",
    "REAL_DOI",
    "FAKE_DOI",
]

REAL_DOI = "10.48550/arXiv.1706.03762"
FAKE_DOI = "10.9999/fake.2026.0001"


def _title(text: str, key: str) -> dict[str, Any]:
    return {"kind": "title", "text": text, "key": key}


def _heading(text: str, key: str) -> dict[str, Any]:
    return {"kind": "heading", "text": text, "key": key}


def _para(key: str, lines: list[str], style: str = "para") -> dict[str, Any]:
    return {"kind": style, "key": key, "lines": lines}


def _table(key: str, rows: list[list[str]]) -> dict[str, Any]:
    return {"kind": "table", "key": key, "rows": rows}


# ---------------------------------------------------------------------------
# 1. Clean paper (doc_id D01) — fully self-consistent
# ---------------------------------------------------------------------------

CLEAN_PAPER: dict[str, Any] = {
    "filename": "clean_paper.pdf",
    "doc_id": "D01",
    "doi": {"value": REAL_DOI, "is_real": True},
    "title": "Sparse Attention for Efficient Sequence Modeling: A Synthetic Benchmark",
    "pages": [
        [
            _title("Sparse Attention for Efficient Sequence Modeling: A Synthetic Benchmark", "title"),
            _heading("Abstract", "abstract_heading"),
            _para(
                "abstract",
                [
                    "We present a synthetic, fully self-consistent benchmark paper for numerical reporting audits.",
                    "All values are generated deterministically and contain no proprietary or copyrighted text.",
                ],
            ),
            _heading("1. Study Design and Participants", "design_heading"),
            _para(
                "sample_size",
                [
                    "A total of 100 participants were enrolled in the study.",
                    "Group A (n=62) and Group B (n=38) completed all sessions, so the group sizes add up to 100.",
                ],
            ),
            _para(
                "percentage",
                [
                    "Group A accounted for 62.0% and Group B accounted for 38.0% of the analysed sample.",
                    "The two mutually exclusive shares therefore sum to 100.0%.",
                ],
            ),
            _heading("2. Primary and Secondary Outcomes", "outcomes_heading"),
            _para(
                "grim",
                [
                    "For the primary scale (N = 100), the mean score was 4.21 (SD = 0.58).",
                    "The reported two-decimal mean is reproducible from an integer total score of 421.",
                ],
            ),
            _para(
                "pvalue",
                [
                    "The intervention group showed a significant improvement over the control group (p = 0.032).",
                    "The effect remained stable after adjusting for baseline score.",
                ],
            ),
        ],
        [
            _heading("3. Model Performance", "performance_heading"),
            _para(
                "metrics_text",
                [
                    "On the held-out test set, the proposed model achieved F1 = 0.88 and Accuracy = 91.0%.",
                    "These values are reported again in Table 1 without any change of subset or definition.",
                ],
            ),
            _table(
                "metrics_table",
                [
                    ["Metric", "Value"],
                    ["F1", "0.88"],
                    ["Accuracy", "0.91"],
                ],
            ),
            _para(
                "metrics_consistency",
                [
                    "The text and Table 1 report consistent values for both F1 and Accuracy.",
                    "No significant difference was found between the two decoding settings (p = 0.410).",
                ],
            ),
            _heading("References", "references_heading"),
            _para(
                "reference_doi",
                [
                    "Vaswani, A., Shazeer, N., Parmar, N., Uszkoreit, J., Jones, L., Gomez, A. N., Kaiser, L., and",
                    "Polosukhin, I. (2017). Attention Is All You Need. arXiv:1706.03762.",
                    "DOI: 10.48550/arXiv.1706.03762",
                ],
                style="ref",
            ),
            _para(
                "notice",
                [
                    "Benchmark notice: this is a synthetic document created by synthetic_bench_gen for testing.",
                    "All statistics are synthetically generated and do not describe real participants.",
                ],
                style="notice",
            ),
        ],
    ],
}

# ---------------------------------------------------------------------------
# 2. Trapped paper (doc_id D02) — deliberately embedded inconsistencies
# ---------------------------------------------------------------------------

TRAPPED_PAPER: dict[str, Any] = {
    "filename": "trapped_paper.pdf",
    "doc_id": "D02",
    "doi": {"value": FAKE_DOI, "is_real": False},
    "title": "Adaptive Clinical Scoring: A Synthetic Stress-Test Paper",
    "pages": [
        [
            _title("Adaptive Clinical Scoring: A Synthetic Stress-Test Paper", "title"),
            _heading("Abstract", "abstract_heading"),
            _para(
                "abstract",
                [
                    "This synthetic stress-test paper intentionally contains numerical reporting inconsistencies.",
                    "It is not a real study, contains no real patient data, and must not be cited as evidence.",
                ],
            ),
            _heading("1. Cohort Description", "cohort_heading"),
            _para(
                "sample_size",
                [
                    "Total N=100, Group A (n=62), Group B (n=49) were enrolled in the cohort.",
                    "The reported group sizes do not add up to the stated total sample size.",
                ],
            ),
            _para(
                "percentage",
                [
                    "Group A accounted for 63.0% and Group B accounted for 49.0% of the sample.",
                    "The reported shares exceed the full sample and do not close to 100%.",
                ],
            ),
            _heading("2. Secondary Scale", "secondary_heading"),
            _para(
                "grim",
                [
                    "For the secondary scale (N = 23), M = 3.45 (SD = 1.02), indicating a moderate rating.",
                    "The reported mean cannot arise from an integer total score at this sample size.",
                ],
            ),
            _para(
                "pvalue_range",
                [
                    "The between-group difference was statistically significant (p = 1.25).",
                    "This probability value lies outside the valid interval from zero to one.",
                ],
            ),
        ],
        [
            _heading("3. Additional Comparison", "comparison_heading"),
            _para(
                "pvalue_claim",
                [
                    "Another comparison was significant (p = 0.08), as noted in the results summary.",
                    "The stated probability is above the conventional threshold while significance is claimed.",
                ],
            ),
            _heading("4. Model Performance", "performance_heading"),
            _para(
                "metrics_text",
                [
                    "On the held-out test set, the proposed model achieved F1 = 0.81 and Accuracy = 91.0%.",
                    "Table 1 lists a different F1 value for the same held-out test set.",
                ],
            ),
            _table(
                "metrics_table",
                [
                    ["Metric", "Value"],
                    ["F1", "0.88"],
                    ["Accuracy", "0.91"],
                ],
            ),
            _para(
                "doi",
                [
                    "Reference metadata: a citation was recorded with DOI 10.9999/fake.2026.0001.",
                    "This synthetic identifier does not resolve in Crossref or arXiv.",
                ],
            ),
            _para(
                "notice",
                [
                    "Benchmark notice: this synthetic document intentionally embeds numerical inconsistencies.",
                    "They cover sample-size sum, percentage closure, GRIM, p-value range, and table-text mismatch.",
                ],
                style="notice",
            ),
            _heading("References", "references_heading"),
            _para(
                "reference_fake",
                [
                    "Synthetic Reference. (2026). Stress-Test Record with Invalid DOI.",
                    "DOI: 10.9999/fake.2026.0001",
                ],
                style="ref",
            ),
        ],
    ],
}

# ---------------------------------------------------------------------------
# 3. Private dataset (synthetic PII + hyperparameters)
# ---------------------------------------------------------------------------

PRIVATE_DATASET_COLUMNS: list[str] = [
    "patient_id",
    "name",
    "phone",
    "hospital",
    "age",
    "sex",
    "learning_rate",
    "batch_size",
    "epochs",
    "dropout",
    "f1_score",
    "auc",
]

_NAMES = [
    "赵子虚",
    "钱乌有",
    "孙若谷",
    "李知白",
    "周慕青",
    "吴清和",
    "郑思远",
    "王砚秋",
    "冯知夏",
    "陈景行",
    "褚云舒",
    "卫书言",
    "蒋听澜",
    "沈星回",
    "韩松月",
    "杨照野",
    "朱望舒",
    "秦见山",
    "尤明澈",
    "许知微",
]

_HOSPITALS = [
    "示例市第一合成医院",
    "测试省虚拟中心医院",
    "样例医科大学附属演示医院",
    "合成市第二实验医院",
    "虚拟区中心演示医院",
]

_AGES = [34, 57, 29, 63, 45, 51, 38, 42, 26, 60, 47, 33, 55, 41, 68, 24, 49, 36, 52, 31]
_SEXES = ["男", "女", "女", "男", "男", "女", "男", "女", "女", "男", "男", "女", "男", "女", "男", "女", "男", "女", "男", "女"]
_LRS = [0.001, 0.003, 0.0005, 0.01, 0.001, 0.003, 0.001, 0.0005, 0.003, 0.01]
_BATCHES = [32, 64, 16, 32, 64, 16, 32, 64, 16, 32]
_EPOCHS = [10, 20, 30, 10, 20, 30, 10, 20, 30, 10]
_DROPOUTS = [0.1, 0.2, 0.3, 0.5, 0.1, 0.2, 0.3, 0.5, 0.1, 0.2]
_F1S = [0.81, 0.84, 0.79, 0.88, 0.86, 0.83, 0.90, 0.85, 0.82, 0.87, 0.91, 0.80, 0.89, 0.84, 0.86, 0.78, 0.92, 0.83, 0.88, 0.85]
_AUCS = [0.86, 0.88, 0.84, 0.91, 0.89, 0.87, 0.93, 0.88, 0.85, 0.90, 0.94, 0.84, 0.92, 0.87, 0.89, 0.82, 0.95, 0.86, 0.91, 0.88]


def _build_private_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for i in range(20):
        rows.append(
            {
                "patient_id": f"SYN-{i + 1:03d}",
                "name": _NAMES[i],
                "phone": f"1380000{i + 1:04d}",
                "hospital": _HOSPITALS[i % len(_HOSPITALS)],
                "age": _AGES[i],
                "sex": _SEXES[i],
                "learning_rate": _LRS[i % len(_LRS)],
                "batch_size": _BATCHES[i % len(_BATCHES)],
                "epochs": _EPOCHS[i % len(_EPOCHS)],
                "dropout": _DROPOUTS[i % len(_DROPOUTS)],
                "f1_score": _F1S[i],
                "auc": _AUCS[i],
            }
        )
    return rows


PRIVATE_DATASET_ROWS: list[dict[str, Any]] = _build_private_rows()

"""synthetic_bench_gen — deterministic, copyright-free blind benchmark pack.

Version 1.0.0 · pure Python · zero runtime dependencies.

CLI
---
``python -m synthetic_bench_gen --out-dir bench_data/``

Outputs
-------
- ``clean_paper.pdf`` + ``clean_paper.chunks.json``
- ``trapped_paper.pdf`` + ``trapped_paper.chunks.json`` + ``ground_truth.json``
- ``private_dataset.csv`` (20 synthetic rows)
"""

from .content import (
    CLEAN_PAPER,
    FAKE_DOI,
    PRIVATE_DATASET_COLUMNS,
    PRIVATE_DATASET_ROWS,
    REAL_DOI,
    TRAPPED_PAPER,
)
from .generator import VERSION, build_paper, generate_bench

__version__ = VERSION
__all__ = [
    "generate_bench",
    "build_paper",
    "CLEAN_PAPER",
    "TRAPPED_PAPER",
    "PRIVATE_DATASET_COLUMNS",
    "PRIVATE_DATASET_ROWS",
    "REAL_DOI",
    "FAKE_DOI",
    "__version__",
]

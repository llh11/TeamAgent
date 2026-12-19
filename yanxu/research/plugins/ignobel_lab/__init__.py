"""B06 · 趣研实验室（ignobel_lab）。"""
from .core import (
    DEFAULT_DATASET,
    MODULE_NAME,
    VERSION,
    generate_paper,
    pearson,
    run_ignobel,
    spearman,
    threshold_analysis,
)

__all__ = [
    "MODULE_NAME",
    "VERSION",
    "DEFAULT_DATASET",
    "pearson",
    "spearman",
    "threshold_analysis",
    "generate_paper",
    "run_ignobel",
]

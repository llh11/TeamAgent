"""doc_anchor_lib：多文献解析与段落锚点库。"""
from .core import MODULE_NAME, VERSION, parse_corpus

__version__ = VERSION
__all__ = ["parse_corpus", "MODULE_NAME", "VERSION"]

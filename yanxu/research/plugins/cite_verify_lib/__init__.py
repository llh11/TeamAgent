"""cite_verify_lib：零幻觉文献引用核验工具库。"""
from .core import MODULE_NAME, VERSION, verify_citations

__version__ = VERSION
__all__ = ["verify_citations", "MODULE_NAME", "VERSION"]

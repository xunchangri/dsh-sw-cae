"""领域异常。数值代码遇到非法输入一律抛这里的异常，绝不静默产生 NaN。"""
from __future__ import annotations


class CaeError(Exception):
    """swcae 所有自定义异常的基类。"""


class InputError(CaeError, ValueError):
    """输入值非法（非有限、非正、越界、形状不对）。"""


class UnitError(InputError):
    """单位缺失、未知或量纲不符。"""


class SingularSystemError(CaeError):
    """刚度矩阵奇异：约束不足（机构）或刚度为零。"""


class MeshError(InputError):
    """三角网格不合法（索引越界、不封闭、退化）。"""

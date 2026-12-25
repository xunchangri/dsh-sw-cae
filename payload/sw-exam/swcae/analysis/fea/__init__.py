"""一维有限元：3D 框架单元（轴向 + 扭转 + 双平面弯曲，可选 Timoshenko 剪切）。

分层：linalg（求解器）← section（截面）← frame（单元/装配/求解/内力）← shaft（阶梯轴建模与应力）；
analytic 是独立的解析对照，不调用前面任何一个，用来验证它们。
"""
from swcae.analysis.fea.frame import Dof, Element, FrameModel, FrameSolution, LoadCase, NodalLoad, SectionForces, UniformLoad
from swcae.analysis.fea.section import Section, circular
from swcae.analysis.fea.shaft import PointLoad, ShaftCase, ShaftSegment, ShaftSolution, ShaftSpec, ShaftSupport, solve_shaft

__all__ = ["Dof", "Element", "FrameModel", "FrameSolution", "LoadCase", "NodalLoad", "PointLoad", "Section",
           "SectionForces", "ShaftCase", "ShaftSegment", "ShaftSolution", "ShaftSpec", "ShaftSupport", "UniformLoad",
           "circular", "solve_shaft"]

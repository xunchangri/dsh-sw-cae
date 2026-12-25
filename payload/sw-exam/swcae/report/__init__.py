"""报告模型与渲染（纯函数，不写文件）。"""
from swcae.report.model import Report, Section, Table
from swcae.report.render import fmt, to_json, to_markdown

__all__ = ["Report", "Section", "Table", "fmt", "to_json", "to_markdown"]

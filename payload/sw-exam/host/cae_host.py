"""host/run_cae_*.py 的公共部分：路径、日志双写、固定前缀输出、看门狗占位 JSON、退出码。

退出码：0 全部采集成功；2 部分或全部不可用；3 看门狗强制退出。输出只写 cae_out/。
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TextIO

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for _p in (HERE, ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from swexam import log, watchdog  # noqa: E402

from swcae.adapters.solidworks import SolidWorksSession, SolidWorksUnavailable  # noqa: E402
from swcae.adapters.workspace import copy_assembly  # noqa: E402
from swcae.cli import write_report  # noqa: E402
from swcae.core.result import PortError, Status, jsonable  # noqa: E402
from swcae.report import Report  # noqa: E402

__all__ = ["DEFAULT_ASM", "EXIT_OK", "EXIT_PARTIAL", "OUT", "ROOT", "SAVED", "TMP", "Path", "emit", "emit_errors",
           "opened_assembly", "run", "save", "write_json"]

def _env_dir(name: str) -> Path | None:
    """插件/外部调用可用环境变量重定向输出与默认输入；不设时保持原行为（全部相对本仓库）。"""
    raw = os.environ.get(name, "").strip()
    return Path(raw).expanduser().resolve() if raw else None


# 环境变量是可移植性的唯一接缝：SWCAE_OUT 写报告的目录；SWCAE_ASSEMBLY 默认装配；SWCAE_SAVED 旧交付目录。
OUT = _env_dir("SWCAE_OUT") or Path(ROOT, "cae_out")
LOGS = OUT / "host_logs"
TMP = OUT / "tmp"
SAVED = _env_dir("SWCAE_SAVED") or Path(ROOT, "SAVED_deliverables_182950")
DEFAULT_ASM = _env_dir("SWCAE_ASSEMBLY") or SAVED / "ZP.SLDASM"
EXIT_OK, EXIT_PARTIAL = 0, 2


class _Tee:
    def __init__(self, *streams: TextIO) -> None:
        self._streams = streams

    def write(self, s: str) -> int:
        for st in self._streams:
            st.write(s)
        return len(s)

    def flush(self) -> None:
        for st in self._streams:
            st.flush()


def emit(area: str, item: str, status: Status | str, detail: object = "") -> None:
    """固定格式 CAE|AREA|ITEM|STATUS|detail，便于 grep。"""
    st = status.value if isinstance(status, Status) else status
    log(f"CAE|{area}|{item}|{st}|{str(detail).replace(chr(10), ' ')[:400]}")


def emit_errors(area: str, errors: tuple[PortError, ...] | list[PortError], limit: int = 12) -> None:
    for e in errors[:limit]:
        emit(area, e.step, "error", f"{e.type}: {e.message} hresult={e.hresult}")
    if len(errors) > limit:
        emit(area, "errors", "error", f"另有 {len(errors) - limit} 条见 JSON")


def write_json(name: str, data: object) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    path.write_text(json.dumps(jsonable(data), ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def save(area: str, report: Report, stem: str) -> int:
    js, md = write_report(report, OUT, stem)
    emit_errors(area, report.errors)
    emit(area, "report", report.status, f"{js} | {md}")
    return EXIT_OK if report.status is Status.OK else EXIT_PARTIAL


@contextmanager
def opened_assembly(source: Path) -> Iterator[SolidWorksSession]:
    """复制装配到 cae_out/tmp → 只读打开 → 退出时关闭自己开的文档并删副本。"""
    copy = copy_assembly(source, TMP)
    emit("SW", "copy", Status.OK, f"{copy.assembly} parts={copy.n_parts}")
    session: SolidWorksSession | None = None
    try:
        session = SolidWorksSession(log=log)
        emit("SW", "connect", Status.OK, f"revision={session.revision}")
        session.open_assembly(str(copy.assembly))
        paths = session.component_paths()
        outside = sorted({p for p in paths.values() if not p.lower().startswith(str(copy.root).lower())})
        emit("SW", "components", Status.OK, f"count={len(paths)} loaded_outside_copy={len(outside)} {outside[:3]}")
        yield session
    finally:
        if session is not None:
            session.close()
        copy.remove()


def run(tag: str, seconds: float, body: Callable[[], int], result_json: str | None = None) -> int:
    """统一入口：双写日志、看门狗、兜底异常。result_json 先写成 unavailable，跑完再被真实结果覆盖。"""
    LOGS.mkdir(parents=True, exist_ok=True)
    start = time.time()
    path = LOGS / f"{tag}_{time.strftime('%Y%m%d_%H%M%S')}.log"
    stdout: Any = sys.stdout
    with path.open("w", encoding="utf-8") as fh:
        sys.stdout = _Tee(stdout, fh)
        try:
            if result_json is not None:
                write_json(result_json, {"status": Status.UNAVAILABLE,
                                         "errors": [PortError(tag, "NotFinished", "脚本未跑完（看门狗或崩溃）")]})
            watchdog(seconds, f"cae_{tag}")
            try:
                code = body()
            except SolidWorksUnavailable as e:
                errors = e.errors or (PortError("connect", type(e).__name__, str(e)),)
                emit(tag.upper(), "solidworks", Status.UNAVAILABLE, e)
                emit_errors(tag.upper(), errors)
                if result_json is not None:
                    write_json(result_json, {"status": Status.UNAVAILABLE, "reason": str(e), "errors": errors})
                code = EXIT_PARTIAL
            except Exception as e:
                log(traceback.format_exc())
                emit(tag.upper(), "script", "error", f"{type(e).__name__}: {e}")
                if result_json is not None:
                    write_json(result_json, {"status": Status.UNAVAILABLE,
                                             "errors": [PortError("script", type(e).__name__, str(e)[:300])]})
                code = EXIT_PARTIAL
            emit(tag.upper(), "exit", "done", f"code={code} wall={time.time() - start:.0f}s log={path}")
            return code
        finally:
            sys.stdout = stdout

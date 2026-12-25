"""把装配连同零件复制到一次性目录再打开：SOLIDWORKS 按“装配所在目录”优先找引用，原件不会被加载或加锁。"""
from __future__ import annotations

import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from swcae.core.errors import InputError


@dataclass(frozen=True)
class AssemblyCopy:
    root: Path
    assembly: Path
    n_parts: int

    def remove(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)


def copy_assembly(assembly: Path, tmp_root: Path) -> AssemblyCopy:
    """复制 X.SLDASM 及同目录与 parts\\ 下的 SLDPRT（跳过 ~$ 锁文件）。保持相对目录结构。"""
    if not assembly.is_file():
        raise InputError(f"装配文件不存在：{assembly}")
    root = tmp_root / f"run_{time.strftime('%Y%m%d_%H%M%S')}_{time.monotonic_ns() % 100000}"
    root.mkdir(parents=True)
    n = 0
    for sub in ("", "parts"):
        src = assembly.parent / sub
        if not src.is_dir():
            continue
        for f in sorted(src.iterdir()):
            if f.suffix.upper() == ".SLDPRT" and not f.name.startswith("~$"):
                (root / sub).mkdir(exist_ok=True)
                shutil.copy2(f, root / sub / f.name)
                n += 1
    dst = root / f"{assembly.stem}_cae{assembly.suffix}"
    shutil.copy2(assembly, dst)
    return AssemblyCopy(root, dst, n)

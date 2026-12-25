"""cae_doctor.py — 插件/新机器上的只读环境体检（不连接 SolidWorks、不启动任何进程）。

用法：python cae_doctor.py            # 打印一行 JSON 到 stdout
检查：Python 版本、swcae 纯计算包、随包 host 脚本、comtypes/pywin32、SolidWorks COM 注册（Windows 注册表）。
退出码 0 = 体检本身完成（是否就绪看 JSON.ok / solidworks_ready）；1 = 体检脚本自身失败。
"""
from __future__ import annotations

import importlib
import json
import platform
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

REQUIRED_SCRIPTS = (
    "cae_host.py",
    "swexam.py",
    "run_cae_probe.py",
    "run_cae_interference.py",
    "run_cae_motion.py",
    "run_cae_fea.py",
    "run_cae_strength.py",
    "run_cae_whatif.py",
)
HOST = Path(__file__).resolve().parent


def _version_of(module: str) -> dict[str, Any]:
    try:
        m = importlib.import_module(module)
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    v = getattr(m, "__version__", None)
    return {"ok": True, "version": str(v) if v is not None else "installed"}


def _solidworks_registered() -> dict[str, Any]:
    if sys.platform != "win32":
        return {"ok": False, "error": "仅 Windows 可做 SolidWorks COM 自动化（当前平台 " + sys.platform + "）"}
    try:
        import winreg
    except Exception as e:
        return {"ok": False, "error": f"winreg: {type(e).__name__}: {e}"}
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"SldWorks.Application\CLSID") as k:
            clsid, _ = winreg.QueryValueEx(k, "")
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\LocalServer32") as k:
            exe, _ = winreg.QueryValueEx(k, "")
        return {"ok": True, "clsid": str(clsid), "server": str(exe)}
    except Exception as e:
        return {"ok": False, "error": f"SolidWorks COM 未注册: {type(e).__name__}: {e}"}


def main() -> int:
    try:
        py_ok = sys.version_info >= (3, 11)
        checks: dict[str, Any] = {
            "python": {"ok": True, "version": platform.python_version(), "executable": sys.executable,
                       "at_least_3_11": py_ok},
            "swcae": _version_of("swcae"),
            "comtypes": _version_of("comtypes"),
            "win32com": _version_of("win32com"),
            "pythoncom": _version_of("pythoncom"),
            "host_scripts": {"ok": all((HOST / n).is_file() for n in REQUIRED_SCRIPTS),
                             "missing": [n for n in REQUIRED_SCRIPTS if not (HOST / n).is_file()]},
            "solidworks_registry": _solidworks_registered(),
        }
        pure_ok = bool(checks["swcae"]["ok"] and checks["host_scripts"]["ok"] and py_ok)
        com_ok = bool(checks["comtypes"]["ok"] and checks["win32com"]["ok"] and checks["solidworks_registry"]["ok"])
        report = {
            "ok": pure_ok,
            "pure_cae_ready": pure_ok,
            "solidworks_ready": com_ok,
            "platform": sys.platform,
            "payload_root": str(ROOT),
            "checks": checks,
            "hint": None if com_ok else (
                "纯计算（运动学/FEA/强度/网格干涉）只需 Python；SOLIDWORKS 实测还需：Windows + 已装 SolidWorks 且 COM 已注册 + "
                "当前 Python 装有 comtypes 和 pywin32（见 checks）。"
            ),
        }
        sys.stdout.write(json.dumps(report, ensure_ascii=False) + "\n")
        return 0
    except Exception as e:
        sys.stdout.write(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False) + "\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from swcae.adapters.base import InterferenceRun
from swcae.analysis.interference import InterferenceFact
from swcae.cases.runs import fea_report, interference_report, kinematics_report, strength_report
from swcae.cases.threading_table import ThreadingTable
from swcae.cli import main
from swcae.core.errors import InputError
from swcae.core.result import PortError, Status
from swcae.report import Report, Section, Table, fmt, to_json, to_markdown

T = ThreadingTable()


class RenderTest(unittest.TestCase):
    def test_numbers(self) -> None:
        self.assertEqual([fmt(v) for v in (None, 0.0, 1.23456, 1e-9, 123456.0, 7, "a|b")],
                         ["—", "0", "1.235", "1.000e-09", "1.235e+05", "7", "a\\|b"])

    def test_table_width_checked(self) -> None:
        with self.assertRaises(InputError):
            Table(("a", "b"), ((1,),))

    def test_errors_are_shown_with_hresult(self) -> None:
        r = Report("t", Status.PARTIAL, (Section("s", ("x",)),), errors=(PortError("Open", "com_error", "坏", -5),))
        self.assertIn("| Open | com_error | -5 | 坏 |", to_markdown(r))
        self.assertEqual(json.loads(to_json(r))["errors"][0]["hresult"], -5)

    def test_all_reports_render(self) -> None:
        for r in (kinematics_report(T), fea_report(T, n_per_segment=1), strength_report(T)):
            self.assertEqual(json.loads(to_json(r))["status"], "ok")
            self.assertIn(f"# {r.title}", to_markdown(r))


class InterferenceReportTest(unittest.TestCase):
    def test_unavailable_never_reads_as_clean(self) -> None:
        run = InterferenceRun(Status.UNAVAILABLE, errors=(PortError("x", "E", "m"),))
        md = to_markdown(interference_report(run, T, "SW"))
        self.assertIn("不代表没有干涉", md)
        self.assertNotIn("COUNT_REAL=0", md)

    def test_counts(self) -> None:
        run = InterferenceRun(Status.OK, (InterferenceFact(("1_a", "2_b"), 5.0),), reported_count=1)
        r = interference_report(run, T, "SW")
        self.assertIn("COUNT_REAL=1", to_markdown(r))


class CliTest(unittest.TestCase):
    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_kinematics_to_stdout(self) -> None:
        code, out, _ = self.run_cli("kinematics", "--pitch", "5")
        self.assertEqual(code, 0)
        self.assertIn("主轴 14.4°，轴向 0.2 mm", out)

    def test_units_are_mandatory(self) -> None:
        code, _, err = self.run_cli("strength", "--torque", "5")
        self.assertEqual(code, 2)
        self.assertIn("缺少单位", err)

    def test_strict_exit_code(self) -> None:
        self.assertEqual(self.run_cli("strength", "--torque", "10 N·m", "--strict")[0], 1)
        self.assertEqual(self.run_cli("strength", "--torque", "10 N·m")[0], 0)

    def test_interference_spec_and_files(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            spec = Path(d, "spec.json")
            spec.write_text(json.dumps({"components": [
                {"name": "3_轴-1", "cylinder": [18, 0, 20]},
                {"name": "2_孔-1", "tube": [17, 25, 0, 10]},
                {"name": "5_板-1", "box": [1, 1, 1], "t": [0, 0, 99]}]}), encoding="utf-8")
            code, out, _ = self.run_cli("interference", "--spec", str(spec), "--strict", "--out", d)
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(Path(d, "interference.json").read_text(encoding="utf-8"))["counts"]["real"], 1)
            self.assertIn("interference.md", out)
            report = str(Path(d, "interference.json"))
            code, out, _ = self.run_cli("reclassify", "--facts", report, "--strict")
            self.assertEqual(code, 1)
            self.assertIn("未归因", out)
            spec.write_text('{"components":[{"name":"x"}]}', encoding="utf-8")
            self.assertEqual(self.run_cli("interference", "--spec", str(spec))[0], 2)


if __name__ == "__main__":
    unittest.main()

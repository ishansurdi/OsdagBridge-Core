"""Focused report regressions for Core issue #119."""

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from osdagbridge_core.core.reports import report_generator as report
from osdagbridge_core.core.reports.chap5 import ch5_design_checks
from osdagbridge_core.core.utils.common import CHECK_NAME_ULS_SHEAR


def test_postcritical_shear_row_reproduces_saved_resistance():
    check = {
        "check_id": 2, "name": CHECK_NAME_ULS_SHEAR,
        "capacity": 1756.38, "demand": 922.23, "dcr": 0.53, "status": "PASS",
        "note": "Vcr=1756.38 kN governs; Kv=7.12, \u03bbw=1.13, \u03c4b=148.800 MPa, Av=12984.000 mm\u00b2",
    }
    output = {"design_results": {"per_girder": {"G1": {"checks": [check]}}}}
    bridge = report.ReportDataBridge(output, {}, None)

    tex = ch5_design_checks([], bridge)

    row = next(line for line in tex.splitlines() if "Design Shear Resistance" in line)
    assert r"A_v \times \tau_b / (1.1 \times 1000)" in row
    assert "IRC 22 Cl. 603.3.3.2" in row and "1756.38 kN" in row
    assert "12984" in tex and "148.8 MPa" in tex
    assert round(12984 * 148.8 / (1.1 * 1000), 2) == check["capacity"]


def test_payload_extraction_error_is_explicit():
    with pytest.raises(RuntimeError, match="Report payload extraction failed"):
        report.build_report_payload(SimpleNamespace(metadata=None), {}, {})


@pytest.mark.parametrize(
    "returncode, writes_pdf, include_log",
    [(0, True, True), (1, False, False), (1, True, False)],
    ids=["compiled-pdf", "no-pdf-keeps-old-file", "compiler-writes-pdf-with-errors"],
)
def test_report_outcome(tmp_path, monkeypatch, returncode, writes_pdf, include_log):
    options = report.ReportOptions(["design_log_window"] if include_log else [], False, False, True)
    metadata = report.ReportMetadata("Audit test", "", "", "", "")
    request = report.ReportRequest(metadata, options, str(tmp_path), "report")
    payload = report.ReportPayload(metadata, options, {}, {}, [], report.ReportFigures())
    payload.log_entries = [
        "[2026-12-21 10:59:24] ==== DESIGN COMPLETED SUCCESSFULLY ====",
        r"INFO C:\private\confidential.osb",
    ]
    existing = tmp_path / "report.pdf"
    existing.write_bytes(b"previous export")

    def compile_pdf(args, **kwargs):
        if writes_pdf:
            (Path(kwargs["cwd"]) / "report.pdf").write_bytes(b"fresh PDF")
        return subprocess.CompletedProcess(args, returncode, b"", b"")

    monkeypatch.setattr(report.subprocess, "run", compile_pdf)
    monkeypatch.setattr(report, "calculate_material_quantities", lambda *_: {})
    monkeypatch.setattr(report, "ReportChartGenerator", lambda *_: SimpleNamespace(
        generate_material_quantity_charts=lambda *_: {},
        generate_utilization_ratio_charts=lambda *_: {},
    ))
    for chapter in ("executive_summary", "ch2_input_parameters", "ch7_quantities"):
        monkeypatch.setattr(report, chapter, lambda *_: "")

    result = report.generate_report(payload, request)

    assert bool(result.pdf_path) is writes_pdf
    assert existing.read_bytes() == (b"fresh PDF" if writes_pdf else b"previous export")
    tex = Path(result.tex_path).read_text(encoding="utf-8")
    assert ("DESIGN COMPLETED SUCCESSFULLY" in tex) is include_log
    assert ("Design log excluded." in tex) is not include_log
    assert r"\setcounter{chapter}{8}\chapter{Design Log}" in tex
    assert "confidential.osb" not in tex

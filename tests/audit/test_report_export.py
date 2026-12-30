"""Opt-in #115 audit of Core design and PDF export using a saved Custom project.

Set OSDAG_REPORT_AUDIT_OSI to the path of an OSI with distinct G1–G3 sections.
The test requires the Core runtime, a LaTeX compiler, and pypdf with layout extraction.
Run pytest with -s to see the PDF and structured result paths.
"""

import json
import os
import re
from pathlib import Path

import pytest
import yaml

from osdagbridge_core.bridge_types.plate_girder.plategirderbridge import PlateGirderBridge
from osdagbridge_core.core.reports.report_generator import ReportMetadata, ReportOptions, ReportRequest
from osdagbridge_core.core.reports.report_utils import _tex
from osdagbridge_core.core.utils.osi_validator import validate_osi_inputs

FIELDS = {
    "Depth": "D_mm",
    "Web": "tw_mm",
    "Top": "bf_top_mm",
    "Bottom": "bf_bot_mm",
}
MEMBERS = ("G1M1", "G2M1", "G3M1")


def _check_pdf(pdf, results, PdfReader):
    reader = PdfReader(pdf)
    table = ""
    for number, page in enumerate(reader.pages, 1):
        text = page.extract_text(extraction_mode="layout")
        if "Table E.2:" in text:
            table += text.split("Table E.2:", 1)[1]
            print(f"Table E.2 begins on PDF page {number}", flush=True)
        elif table:
            table += "\n" + text
        if table and "Table E.3:" in table:
            table = table.split("Table E.3:", 1)[0]
            break
    assert table, "Table E.2 is missing from the saved PDF"
    assert re.search(r"\bG1M1\s+G2M1\s+G3M1\b", table), "Unexpected member order"
    # Layout extraction places the values on the first line of each wrapped row.
    for label, field in FIELDS.items():
        rows = re.findall(rf"(?m)^\s*{label}\s+((?:\d+(?:\.\d+)?[ \t]+){{2}}\d+(?:\.\d+)?)", table)
        expected = [round(results[member][field], 2) for member in MEMBERS]
        assert rows and list(map(float, rows[0].split())) == expected, (label, rows, expected)
    for label, field in (("Top", "tf_top_mm"), ("Bottom", "tf_bot_mm")):
        rows = re.findall(rf"(?m)^\s*{label}\s+((?:\d+(?:\.\d+)?[ \t]+){{2}}\d+(?:\.\d+)?)", table)
        expected = [round(results[member][field], 2) for member in MEMBERS]
        assert len(rows) >= 2 and list(map(float, rows[1].split())) == expected, (label, rows, expected)
    print("PASS: PDF member IDs and all six dimension rows match Core results", flush=True)


def test_report_export_from_saved_osi(tmp_path):
    osi_path = os.environ.get("OSDAG_REPORT_AUDIT_OSI")
    if not osi_path:
        pytest.skip("Set OSDAG_REPORT_AUDIT_OSI to enable the full report export")
    from pypdf import PdfReader

    inputs = yaml.safe_load(Path(osi_path).read_text(encoding="utf-8-sig"))
    validation = validate_osi_inputs(inputs)
    if not validation.is_valid:
        raise ValueError(validation.error_text(limit=10))

    out = tmp_path
    print(f"Artifacts: {out}", flush=True)
    bridge = PlateGirderBridge()
    bridge.set_input(inputs)
    bridge.design()
    computed = bridge.output_dict["design_results"]["per_girder"]
    sections = {member: computed[member.split("M", 1)[0]]["section"] for member in MEMBERS}
    (out / "selected-sections.json").write_text(json.dumps(sections, indent=2, default=str), encoding="utf-8")
    for member, selected in sections.items():
        girder = member.split("M", 1)[0]
        for field, option in (("tw_mm", "web_thickness"), ("bf_top_mm", "top_flange_width"),
                              ("bf_bot_mm", "bottom_flange_width")):
            key = f"member_properties.girder_details.section_input.{option}.{girder}.M1"
            assert selected[field] == float(inputs[key]), (member, field, selected[field], inputs[key])
    assert len({section["tw_mm"] for section in sections.values()}) == len(MEMBERS)
    print("PASS: design computed three distinct sections and retained the Custom inputs", flush=True)

    request = ReportRequest(
        ReportMetadata("Issue 115 report check", "", "", "", ""),
        ReportOptions(["loads", "analysis", "design_checks"], False, True, True),
        str(out), "issue115",
    )
    result = bridge.generate_design_report(request, {})
    assert result.pdf_path and Path(result.pdf_path).is_file(), f"PDF generation failed: {result}"
    tex = Path(result.tex_path).read_text(encoding="utf-8")
    designation_row = next(line for line in tex.splitlines() if "Section Designation &" in line)
    assert [cell.strip() for cell in designation_row.split(" & ")[1:4]] == [
        _tex(sections[member]["designation"]) for member in MEMBERS
    ], designation_row
    print("PASS: generated report source shows each selected designation", flush=True)
    _check_pdf(result.pdf_path, sections, PdfReader)
    print(f"PDF: {result.pdf_path}", flush=True)

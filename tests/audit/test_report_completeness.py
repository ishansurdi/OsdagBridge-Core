import pytest
from osdagbridge_core.core.reports.executive_summary import executive_summary
from osdagbridge_core.core.utils.common import KEY_MP_GD_MEMBER_ID, KEY_TS_NO_OF_GIRDERS


@pytest.mark.parametrize("present", [(1, 2, 3), (1, 3), ()], ids=["distinct", "missing-g2", "no-results"])
def test_summary_reports_each_selected_girder_section(present):
    """Check Table E.2 text only; no PDF or CAD images are generated."""
    fields = ("designation", "D_mm", "tw_mm", "bf_top_mm", "tf_top_mm", "bf_bot_mm", "tf_bot_mm")
    sections = {f"G{i}": {"section": dict(zip(fields, values))} for i, values in (
        (3, ("C", 1300, 16, 320, 20, 320, 20)), (1, ("A", 1100, 12, 340, 18, 400, 20)),
        (2, ("B", 1200, 14, 360, 22, 420, 24))) if i in present}
    inputs = {f"{KEY_MP_GD_MEMBER_ID}.G{i}.M1": f"G{i}M1" for i in (1, 2, 3)}
    inputs[KEY_TS_NO_OF_GIRDERS] = 3
    tex = executive_summary(inputs, {"design_results": {"per_girder": sections}}, {})
    labels = ("Section Designation", "Depth (mm)", "Web thickness (mm)", "Top flange width (mm)",
              "Top flange thickness (mm)", "Bottom flange width (mm)", "Bottom flange thickness (mm)")
    assert "Member ID & G1M1 & G2M1 & G3M1" in tex
    for label, field in zip(labels, fields):
        values = [str(sections[f"G{i}"]["section"][field]) if i in present else "---" for i in (1, 2, 3)]
        assert " & ".join([label, *values]) in tex

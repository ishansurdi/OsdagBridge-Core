"""General checks on a finished report. None of them needs an expected-values file.

run() returns a list of {group, check, where, passed, detail}. Every check works on the
values and pictures printed in the report, so it holds for any OSI.
"""
import math
import re

INPUTS, CALCULATIONS, AGREEMENT, QUALITY, FIGURES = GROUPS = (
    "Inputs in PDF", "Calculations", "Tables agree", "PDF quality", "Figures")
STEEL_DENSITY = (7.6, 8.0)  # t/m3


class Num:
    """A printed number together with the range it was rounded from."""

    def __init__(self, value, half=0.0):
        self.value, self.low, self.high = value, value - half, value + half


def num(text):
    """Read the number in a cell; for "L/800 = 25.0 mm" that is the part after the =."""
    text = str(text or "").split("=")[-1].strip()
    found = re.match(r"([-+]?)([\d,]*\.?\d+)(?:\s*x\s*10\^?\s*([-+]?\d+))?", text)
    if not found:
        return None
    digits = found[2].replace(",", "")
    power = 10.0 ** int(found[3] or 0)
    decimals = len(digits.split(".")[1]) if "." in digits else 0
    return Num(float(found[1] + digits) * power, 0.5 * 10.0 ** -decimals * power)


def show(value):
    return f"{value:,.4g}" if abs(value) < 10000 else f"{value:,.0f}"


class Report:
    def __init__(self, values):
        self.tables, self.results = {}, []
        for v in values:
            self.tables.setdefault(v["table"], {}).setdefault(v["row"], {})[v["column"]] = v["value"]

    def table(self, start):
        return next((rows for name, rows in self.tables.items() if name.lower().startswith(start.lower())), {})

    def cell(self, table, row, column=""):
        for name, cells in self.table(table).items():
            if name.lower().startswith(row.lower()):
                return next((v for c, v in cells.items() if c.lower().startswith(column.lower())), None)
        return None

    def add(self, group, check, where, passed, detail=""):
        self.results.append({"group": group, "check": check, "where": where, "passed": bool(passed), "detail": detail})

    def same(self, group, check, where, printed, wanted, limit=0.005):
        """Compare a printed number with a calculated one, allowing for rounding."""
        if printed is None or wanted is None:
            return
        slack = abs(wanted) * limit
        self.add(group, check, where, printed.low - slack <= wanted <= printed.high + slack,
                 f"PDF shows {show(printed.value)}, should be {show(wanted)}")


def column(cells, *starts):
    return next((v for c, v in cells.items() if c.lower().startswith(starts)), None)


def ratio_fits(demand, capacity, ur):
    if min(abs(capacity.low), abs(capacity.high)) == 0:
        return False
    ends = [d / c for d in (demand.low, demand.high) for c in (capacity.low, capacity.high)]
    step = 2 * (ur.high - ur.value)  # allow truncating as well as rounding
    return min(ends) - step <= ur.value <= max(ends) + step


def passed_word(text):
    word = re.search(r"\b(pass|fail)", str(text or "").lower())
    return None if not word else word[1] == "pass"


def check_ratios(r):
    """UR = demand / capacity, and Pass / Fail follows the UR, in every table that has them."""
    for table, rows in r.tables.items():
        for row, cells in rows.items():
            where = f"{table}: {row}"
            ur = num(column(cells, "ur", "utilization ratio"))
            demand = num(column(cells, "demand", "stress range"))
            capacity = num(column(cells, "capacity", "fatigue limit"))
            status = passed_word(column(cells, "status"))
            if "utilization ratio" in row.lower() and ur is None:
                ur = num(column(cells, "value"))
            if ur and demand and capacity:
                r.add(CALCULATIONS, "UR = demand / capacity", where, ratio_fits(demand, capacity, ur),
                      f"{show(demand.value)} / {show(capacity.value)} = {demand.value / capacity.value if capacity.value else math.inf:.3g}, "
                      f"PDF shows {show(ur.value)}")
            if ur and status is not None:
                r.add(CALCULATIONS, "Pass / Fail follows the UR", where, status == (ur.low <= 1.0),
                      f"UR {show(ur.value)} is marked {'Pass' if status else 'Fail'}")
            allowed, actual = num(column(cells, "allowable")), num(column(cells, "actual"))
            if allowed and actual and status is not None and "spacing" not in table.lower():
                r.add(CALCULATIONS, "Pass / Fail follows the limit", where, status == (actual.low <= allowed.high),
                      f"{show(actual.value)} against {show(allowed.value)} is marked {'Pass' if status else 'Fail'}")


def check_girders(r):
    gamma = num(r.cell("Partial Safety Factors", "gamma_M0")) or Num(1.10)
    sections = r.table("Girder Section Properties")
    girders = sorted({name.split(" / ")[0] for name in sections}, key=lambda g: (len(g), g))
    for g in girders:
        size = {k: num(r.cell("Girder Section Properties", f"{g} / {label}")) for k, label in (
            ("d", "Depth, D"), ("bt", "Top Flange Width"), ("bb", "Bottom Flange Width"),
            ("tt", "Top Flange Thickness"), ("tb", "Bottom Flange Thickness"), ("tw", "Web Thickness"))}
        if any(v is None for v in size.values()):
            continue
        d, bt, bb, tt, tb, tw = (size[k].value for k in ("d", "bt", "bb", "tt", "tb", "tw"))
        web = d - tt - tb
        parts = [(bb * tb, tb / 2, bb * tb ** 3 / 12), (web * tw, tb + web / 2, tw * web ** 3 / 12),
                 (bt * tt, d - tt / 2, bt * tt ** 3 / 12)]
        area = sum(a for a, _, _ in parts)
        centre = sum(a * y for a, y, _ in parts) / area
        inertia = sum(i + a * (y - centre) ** 2 for a, y, i in parts)
        plastic_axis = tb + (area / 2 - bb * tb) / tw if bb * tb < area / 2 else area / 2 / bb
        plastic = 0.0
        for low, high, width in ((0, tb, bb), (tb, tb + web, tw), (tb + web, d, bt)):
            for a, b in ((low, min(high, plastic_axis)), (max(low, plastic_axis), high)):
                if b > a:
                    plastic += width * (b - a) * abs((a + b) / 2 - plastic_axis)
        minor = (bt ** 3 * tt + bb ** 3 * tb + web * tw ** 3) / 12
        torsion = (bt * tt ** 3 + bb * tb ** 3 + web * tw ** 3) / 3
        prop = lambda label: num(r.cell("Girder Section Properties", f"{g} / {label}"))
        ltb = lambda label: num(r.cell("Lateral Torsional Buckling", f"{g} / {label}", "value"))
        shear = lambda label: num(r.cell("Shear Capacity Check", f"{g} / {label}", "value"))
        moment = lambda label: num(r.cell("Moment Capacity Check", f"{g} / {label}", "value"))
        for name, printed, wanted in (
                ("Gross area", prop("Gross Area"), area / 1e2),
                ("Moment of inertia Iz", prop("Moment of Inertia"), inertia / 1e4),
                ("Elastic modulus Zez", prop("Elastic Section"), inertia / max(centre, d - centre) / 1e3),
                ("Plastic modulus Zpz", prop("Plastic Section"), plastic / 1e3),
                ("Minor-axis inertia Iy", ltb("Minor-axis"), minor / 1e4),
                ("Torsional constant J", ltb("Torsional"), torsion / 1e4),
                ("Shear area Av", shear("Shear Area"), web * tw)):
            r.same(CALCULATIONS, f"{name} recalculated from the plate sizes", g, printed, wanted)
        stress, av = shear("Design Shear Stress"), shear("Shear Area")
        if stress and av:
            r.same(CALCULATIONS, "Shear resistance recalculated", g, shear("Shear Buckling Resistance"),
                   av.value * stress.value / gamma.value / 1e3)
        mp, mcr = ltb("Design Bending Strength"), ltb("Elastic Critical")
        if mp and mcr and mcr.value > 0:
            r.same(CALCULATIONS, "LTB slenderness recalculated", g, ltb("Non-dim"),
                   math.sqrt(mp.value * gamma.value / mcr.value), 0.01)
        for name, top, bottom, ur in (
                ("Moment UR = Mu / Md", moment("Applied"), moment("Design Moment"), moment("Utilization")),
                ("Shear UR = Vu / Vd", shear("Applied"), shear("Shear Buckling Resistance"), shear("Utilization"))):
            if top and bottom and ur:
                r.add(CALCULATIONS, name, g, ratio_fits(top, bottom, ur),
                      f"{show(top.value)} / {show(bottom.value)} = {top.value / bottom.value:.3g}, PDF shows {show(ur.value)}")
        for name, start, printed in (("Mu", "max m", moment("Applied")), ("Vu", "max v", shear("Applied"))):
            other = num(r.cell("Governing Combinations", g, start))
            if other and printed:
                r.same(AGREEMENT, f"{name} is the same in the capacity check and the governing table", g, printed, other.value, 0.0005)


def check_bracing(r):
    for member in ("Cross Bracing", "End Diaphragm"):
        sections, slender = r.table(f"{member} - Connection"), r.table(f"{member} - Slenderness")
        factors = {}
        for row, cells in slender.items():
            panel, _, part = row.partition(" / ")
            section = sections.get(row) or next(
                (c for name, c in sections.items() if name.startswith(panel) and part.split()[-1].lower() in name.lower()), {})
            length, printed, radius = num(column(cells, "eff")), num(column(cells, "kl/r")), num(column(section, "r_min"))
            if not (length and printed and radius):
                continue
            r.same(CALCULATIONS, "KL/r = KL / r", f"{member}: {row}", printed, length.value / radius.value)
            factors[row] = (column(cells, "nature"), printed.value * radius.value / length.value)
            limit = num(column(cells, "limit"))
            status = passed_word(column(cells, "limit"))
            if limit and status is not None:
                r.add(CALCULATIONS, "Pass / Fail follows the slenderness limit", f"{member}: {row}",
                      status == (printed.low <= limit.value), f"{show(printed.value)} against {show(limit.value)}")
        for nature in {n for n, _ in factors.values()}:
            group = sorted(f for n, f in factors.values() if n == nature)
            usual = group[len(group) // 2]
            for row, (n, factor) in factors.items():
                if n == nature:
                    r.add(AGREEMENT, "Slenderness uses this member's own section", f"{member}: {row}",
                          abs(factor / usual - 1) < 0.008,
                          f"KL/r does not match r_min of this section ({(factor / usual - 1):+.1%} compared with the other members)")


def highest(rows, *names):
    found = [n.value for n in (num(column(c, *names)) for c in rows.values()) if n]
    return max(found, default=None)


def check_summaries(r):
    outcome, summary = r.table("Design Outcome Summary"), r.table("Overall Design Check Summary")
    details = {"Girder": r.table("Girder Design Summary"), "Cross Bracing": r.table("Cross Bracing Design"),
               "End Diaphragm": r.table("End Diaphragm Design")}
    for member, rows in details.items():
        top = highest(rows, "ur")
        if top is None:
            continue
        printed = num(r.cell("Design Outcome Summary", member, "utilization"))
        if printed:
            r.add(AGREEMENT, "Outcome summary shows the highest UR of the member table", member,
                  abs(printed.value - top) <= 0.0101, f"Outcome summary shows {show(printed.value)}, highest UR in the member table is {show(top)}")
        if member != "Girder":
            for row, cells in summary.items():
                ur = num(column(cells, "ur"))
                if row.startswith(member) and ur and "slender" not in row.lower():
                    r.add(AGREEMENT, "Check summary is not above the member table", row, ur.value <= top + 0.0101,
                          f"Check summary shows {show(ur.value)}, highest UR in the member table is {show(top)}")
    for row, table, label, col in (("Girder - Moment", "Moment Capacity Check", "utilization", "value"),
                                   ("Girder - Shear", "Shear Capacity Check", "utilization", "value"),
                                   ("Girder - Fatigue", "Serviceability - Fatigue", "", "utilization")):
        ur = num(r.cell("Overall Design Check Summary", row, "ur"))
        top = highest({n: c for n, c in r.table(table).items() if label in n.lower()}, col)
        if ur and top is not None:
            r.add(AGREEMENT, "Check summary shows the highest girder UR", row, abs(ur.value - top) <= 0.0101,
                  f"Check summary shows {show(ur.value)}, highest girder UR is {show(top)}")
    top = highest(outcome, "utilization")
    overall, word = num(r.cell("Project Overview", "Overall Utilization")), passed_word(r.cell("Project Overview", "Overall Design Status"))
    if top is not None and overall:
        r.add(AGREEMENT, "Overall UR is the highest member UR", "Project Overview", abs(overall.value - top) <= 0.0101,
              f"Overall shows {show(overall.value)}, highest member UR is {show(top)}")
    if word is not None and top is not None:
        states = [passed_word(column(c, "status")) for c in outcome.values()]
        r.add(AGREEMENT, "Overall Pass / Fail follows the members", "Project Overview", word == (top <= 1.005 and False not in states),
              f"Overall is {'Pass' if word else 'Fail'}, highest member UR is {show(top)}")
    live = num(r.cell("Deflection Summary", "Deflection due to Live"))
    top = highest({n: c for n, c in r.table("Serviceability - Deflection").items() if "live load" in n.lower()}, "actual")
    if live and top is not None:
        r.same(AGREEMENT, "Live load deflection is the highest girder deflection", "Deflection Summary", live, top, 0.001)
    total, camber = (num(r.cell("Deflection Summary", s)) for s in ("Deflection due to Total", "Camber applied"))
    if total and camber:
        r.same(CALCULATIONS, "Net deflection = total - camber", "Deflection Summary",
               num(r.cell("Deflection Summary", "Net Total")), total.value - camber.value, 0.001)


def check_deck(r):
    fck = re.search(r"M\s*(\d+)", r.cell("Material Selection", "Concrete Deck Grade") or "")
    for table, rows in r.tables.items():
        for row, cells in rows.items():
            text = " ; ".join(cells.values())
            bars, area = re.search(r"phi\s*(\d+)\s*@\s*(\d+)", text), re.findall(r"([\d.]+)\s*mm²/m", text)
            if bars and area:
                r.same(CALCULATIONS, "Bar area recalculated", f"{table}: {row}", num(area[-1]),
                       math.pi * int(bars[1]) ** 2 / 4 * 1000 / int(bars[2]))
        for place in {n.split(" / ")[0] for n in rows if "neutral-axis" in n.lower()} if fck else ():
            get = lambda label: next((num(column(c, "value")) for n, c in rows.items()
                                      if n.startswith(place) and label in n.lower()), None)
            steel, depth = get("a_s,prov") or get("provided"), get("effective depth")
            if not (steel and depth):
                continue
            force = 0.87 * 500 * steel.value
            axis = force / (0.36 * float(fck[1]) * 1000)
            r.same(CALCULATIONS, "Deck neutral axis recalculated", f"{table}: {place}", get("neutral-axis"), axis, 0.01)
            r.same(CALCULATIONS, "Deck moment capacity recalculated", f"{table}: {place}", get("moment capacity"),
                   force * (depth.value - 0.42 * axis) / 1e6, 0.01)


def check_materials(r):
    web = [num(r.cell("Girder Section Properties", f"G1 / {k}")) for k in ("Depth, D", "Top Flange Thickness", "Bottom Flange Thickness")]
    for row, cells in r.table("Bill of Materials").items():
        item = column(cells, "item") or row
        volume, quantity, total = (num(column(cells, k)) for k in ("volume", "quantity", "total volume"))
        weight, total_weight = num(column(cells, "weight")), num(column(cells, "total weight"))
        where = f"Bill of Materials: {item}"
        for name, one, all_ in (("Total volume = volume x quantity", volume, total), ("Total weight = weight x quantity", weight, total_weight)):
            if one and quantity and all_:
                low, high = one.low * quantity.value, one.high * quantity.value
                r.add(CALCULATIONS, name, where, low <= all_.high * 1.001 and high >= all_.low * 0.999,
                      f"{show(one.value)} x {show(quantity.value)} = {show(one.value * quantity.value)}, PDF shows {show(all_.value)}")
        if "structural steel" in item.lower() and total and total_weight and total.low > 0:
            low, high = total_weight.low / total.high, total_weight.high / total.low
            r.add(CALCULATIONS, "Steel weight matches its volume", where, low <= STEEL_DENSITY[1] and high >= STEEL_DENSITY[0],
                  f"{show(total_weight.value)} t / {show(total.value)} m3 = {total_weight.value / total.value:.2f} t/m3, steel is about 7.85")
        if item.lower().startswith("stiffeners") and all(web):
            height = num(column(cells, "volume").split("=")[0])
            wanted = (web[0].value - web[1].value - web[2].value) / 1000
            if height:
                r.add(CALCULATIONS, "Stiffener height is in metres", where, 0.5 * wanted <= height.value <= 1.5 * wanted,
                      f"PDF shows {show(height.value)} m, the web is {show(wanted)} m deep")


def check_inputs(r, osi):
    """What the user typed must be what the report prints."""
    for label, table, row, key, limit in (
            ("Span", "Bridge Geometry", "Span", "geometry.span", 0.001),
            ("Carriageway width", "Bridge Geometry", "Carriageway", "geometry.carriageway_width", 0.001),
            ("Skew angle", "Bridge Geometry", "Skew", "geometry.skew_angle", 0.001),
            ("Number of girders", "Typical Section", "No. of Girders", "typical_section.no_of_girders", 0),
            ("Girder spacing", "Typical Section", "Girder Spacing", "typical_section.girder_spacing", 0.001),
            ("Deck overhang", "Typical Section", "Deck Overhang", "typical_section.deck_overhang", 0.001),
            ("Deck thickness", "Typical Section", "Deck Thickness", "typical_section.deck_thickness", 0.001),
            ("Bridge width", "Typical Section", "Overall Bridge", "typical_section.overall_bridge_width", 0.001),
            ("Crash barrier load", "Components", "Crash Barrier Load", "typical_section.crash_barrier.load", 0.001),
            ("Wearing course", "Components", "Wearing Course Thickness", "typical_section.wearing_course.thickness", 0.001)):
        want, printed = num(osi.get(key)), num(r.cell(table, row))
        if want:
            if printed:
                r.same(INPUTS, "Input is printed correctly", label, printed, want.value, limit)
            else:
                r.add(INPUTS, "Input is printed correctly", label, False, "Not found in the PDF")
    for label, table, row, key in (
            ("Footpath", "Bridge Geometry", "Footpath", "geometry.footpath"),
            ("Median", "Bridge Geometry", "Include Median", "geometry.include_median"),
            ("Girder steel", "Material", "Girder Steel", "material.girder"),
            ("Cross bracing steel", "Material", "Cross Bracing Steel", "material.cross_bracing"),
            ("End diaphragm steel", "Material", "End Diaphragm Steel", "material.end_diaphragm"),
            ("Deck concrete", "Material", "Concrete Deck", "material.deck")):
        want, printed = str(osi.get(key) or ""), r.cell(table, row) or ""
        if want:
            r.add(INPUTS, "Input is printed correctly", label, want.replace(" ", "").lower() == printed.replace(" ", "").lower(),
                  f"OSI has {want}, PDF shows {printed or 'nothing'}")
    if osi.get("geometry.design_mode") != "Custom":
        return  # other modes choose the sections themselves
    base = "member_properties.girder_details.section_input."
    for name, value in osi.items():
        found = re.match(re.escape(base) + r"(depth|web_thickness|(?:top|bottom)_flange_(?:width|thickness))\.(G\d+)\.M1$", name)
        if found and num(value):
            label = {"depth": "Depth, D", "web_thickness": "Web Thickness"}.get(found[1], found[1].replace("_", " "))
            printed = num(r.cell("Girder Section Properties", f"{found[2]} / {label}"))
            if printed:
                r.same(INPUTS, "Girder size is printed correctly", f"{found[2]} {label.lower()}", printed, num(value).value, 0.0005)
    for member, folder in (("Cross Bracing", "cross_bracing_details"), ("End Diaphragm", "end_diaphragm_details")):
        for name, value in osi.items():
            found = re.match(rf"member_properties\.{folder}\.bracing_section_designation\.(G\d+)(G\d+)(?:\.\w+)?$", name)
            printed = r.cell(f"{member} - Connection", f"{found[1]}-{found[2]} / Diagonal", "section") if found else None
            if printed and value:
                sizes = lambda t: re.findall(r"\d+(?:\.\d+)?", str(t))[-3:]
                r.add(INPUTS, "Bracing size is printed correctly", f"{member} {found[1]}-{found[2]}", sizes(value) == sizes(printed),
                      f"OSI has {value}, PDF shows {printed}")


def check_text(r, values):
    for v in values:
        if re.search(r"(?<![\w.])(?:nan|none|inf|null|undefined)(?![\w.])|\?\?", v["value"], re.I) and v["value"].lower() != "none":
            r.add(QUALITY, "No broken values in tables", f"{v['table']}: {v['row']}", False, f"{v['column']} shows {v['value']}")
    r.add(QUALITY, "No broken values in tables", "All tables", True)


def slab_cover(image):
    """Share of the bridge width covered by the white deck slab in the cross-section figure."""
    image = image.convert("RGB")
    width, height = image.size
    pixels = image.load()
    left, right, slab = width, 0, None
    for y in range(height // 10, height):
        back = pixels[0, y]
        if min(back) > 245:
            continue
        drawn = [x for x in range(width) if max(abs(a - b) for a, b in zip(pixels[x, y], back)) > 12]
        if not drawn:
            continue
        left, right = min(left, drawn[0]), max(right, drawn[-1])
        white = [x for x in drawn if min(pixels[x, y]) >= 250]
        if len(white) > width * 0.4:
            slab = (min(white[0], slab[0]), max(white[-1], slab[1])) if slab else (white[0], white[-1])
    return (slab[1] - slab[0]) / (right - left) if slab and right > left else 0.0


def check_pdf(r, path):
    """Page-level checks. Returns numbers for the summary."""
    import io

    import pymupdf
    from PIL import Image

    pdf, figures, text_all = pymupdf.open(path), {}, ""
    for number, page in enumerate(pdf, 1):
        text, pictures = page.get_text(), page.get_image_info(xrefs=True)
        text_all += text
        drawings = page.get_drawings() if len(text.split()) < 25 and not pictures else []
        r.add(QUALITY, "No empty pages", f"Page {number}", len(text.split()) >= 25 or pictures or len(drawings) > 20, "Page has no content")
        outside = [w[4] for w in page.get_text("words") if w[2] > page.rect.x1 + 1 or w[0] < -1 or w[3] > page.rect.y1 + 1]
        r.add(QUALITY, "Text stays on the page", f"Page {number}", not outside, "Cut off: " + " ".join(outside[:8]))
        broken = re.findall(r"\?\?|\\[a-zA-Z]{3,}|(?<![\w.])nan(?![\w.])", text)
        r.add(QUALITY, "No unresolved references or LaTeX code", f"Page {number}", not broken, "Shows " + " ".join(broken[:5]))
        captions = re.findall(r"Figure\s+(\d+(?:\.\d+)?)\s*[:–]\s*([^\n]+)", text)
        placed = [p for p in pictures if p["width"] >= 60]
        for index, (label, title) in enumerate(captions):
            if ". ." in title or len(captions) > 6:
                continue  # list of figures
            figures[label] = (title.strip(), number, placed[index] if len(placed) == len(captions) else (placed or [None])[0])
    for label, (title, number, picture) in figures.items():
        where = f"Figure {label} {title} (page {number})"
        vector = picture is None and len(pdf[number - 1].get_drawings()) > 20
        r.add(FIGURES, "Figure is present", where, picture or vector, "Caption without a picture")
        if not picture or not picture.get("xref"):
            continue
        image = Image.open(io.BytesIO(pdf.extract_image(picture["xref"])["image"])).convert("RGB")
        small = image.resize((min(image.width, 400), min(image.height, 400)))
        colours = small.getcolors(small.width * small.height)
        r.add(FIGURES, "Figure is not blank", where, len(colours) > 5, "One flat colour")
        # The bracing drawings are screen captures, 77 to 97 dpi depending on the screen of the test machine.
        dpi = picture["width"] / max((picture["bbox"][2] - picture["bbox"][0]) / 72, 0.01)
        r.add(FIGURES, "Figure is sharp enough to print", where, dpi >= 70, f"{dpi:.0f} dpi")
        if re.match(r"typical cross.section", title, re.I) and image.width > 500 and "." in label:
            cover = slab_cover(image)
            r.add(FIGURES, "Deck and footpath slab cover the full width", where, cover >= 0.96,
                  f"The slab covers {cover:.0%} of the bridge width, so part of it is missing")
    r.add(QUALITY, "Report has figures", "Whole PDF", figures, "No figure captions found")
    return {"pages": len(pdf), "figures": len(figures), "size_mb": round(path.stat().st_size / 1e6, 2)}


def run(values, osi, pdf=None):
    r, numbers = Report(values), {}
    steps = [(CALCULATIONS, check_ratios), (CALCULATIONS, check_girders), (CALCULATIONS, check_bracing), (AGREEMENT, check_summaries),
             (CALCULATIONS, check_deck), (CALCULATIONS, check_materials), (INPUTS, lambda r: check_inputs(r, osi)),
             (QUALITY, lambda r: check_text(r, values))]
    if pdf:
        steps.append((QUALITY, lambda r: numbers.update(check_pdf(r, pdf))))
    for group, step in steps:
        try:
            step(r)
        except Exception as error:  # one unusual table must not hide the other results
            r.add(group, "The checker could read the report", getattr(step, "__name__", "check"), False, f"{type(error).__name__}: {error}")
    return r.results, numbers

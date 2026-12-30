"""Read every table value from a report, check it, compare it with the base branch, write the PR comment.

python pdf_values.py check <case.osi> <results folder>
python pdf_values.py report <folder with all results> <comment.md>
"""
import csv
import json
import os
import re
import sys
from pathlib import Path

FIELDS = ["table", "row", "column", "value"]
DEFAULT_TOLERANCE = 1.0  # percent, used when the expected file gives none
NUMBER = re.compile(r"^([-+]?\d[\d,]*(?:\.\d+)?|[-+]?\.\d+)(?:\s*x\s*10\^?([-+]?\d+)|[eE]([-+]?\d+))?\s*([^\d]*)$")


def split_top(text, separator):
    """Split at a separator, ignoring any inside braces."""
    parts, depth, start, i = [], 0, 0, 0
    while i < len(text):
        if depth == 0 and text.startswith(separator, i):
            parts.append(text[start:i])
            i += len(separator)
            start = i
        elif text[i] == "\\":
            i += 2
        else:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
    return parts + [text[start:]]


def argument(text, start):
    """Return the {...} argument at or after start, and where it ends."""
    start = text.index("{", start)
    depth, i = 0, start
    while True:
        if text[i] == "\\":
            i += 2
            continue
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
        if depth == 0:
            return text[start + 1:i - 1], i


def clean(text):
    """Turn a LaTeX cell into the plain text a reader sees."""
    for command, skipped in (("multirow", 2), ("multicolumn", 2), ("parbox", 1), ("makecell", 0)):
        while (found := re.search(r"\\" + command + r"(?![a-zA-Z])\*?(?:\[[^]]*\])*", text)):
            end = found.end()
            for _ in range(skipped):
                _, end = argument(text, end)
            body, end = argument(text, end)
            text = text[:found.start()] + body + text[end:]
    text = re.sub(r"\\(?:cellcolor|textcolor|color|rowcolor)(?:\[[^]]*\])?\{[^}]*\}", "", text)
    text = re.sub(r"\\(?:times)(?![a-zA-Z])", " x ", text)
    text = re.sub(r"\\(?:leq?)(?![a-zA-Z])", "<=", text)
    text = re.sub(r"\\(?:geq?)(?![a-zA-Z])", ">=", text)
    text = re.sub(r"\\(?:allowbreak|centering|small|footnotesize|itshape|bfseries|hline|noindent|quad|qquad)(?![a-zA-Z])", " ", text)
    text = re.sub(r"\\[,;:! ]|\\\\\*?(?:\[[^]]*\])?", " ", text)
    text = re.sub(r"\\-", "", text)
    text = re.sub(r"\\textsuperscript(?![a-zA-Z])", "^", text)
    text = re.sub(r"\\textsubscript(?![a-zA-Z])", "_", text)
    text = text.replace(r"\textasciitilde", " ").replace(r"\sdstar", "*").replace(r"\textminus", "-")
    text = re.sub(r"\\(?:textbf|textit|textnormal|text|mathrm|emph|mathbf|ensuremath)(?![a-zA-Z])", "", text)
    text = text.replace("~", " ").replace("---", "-").replace("--", "-")
    text = re.sub(r"\\([%&_#$])", r"\1", text)
    text = re.sub(r"\\([a-zA-Z]+)", r"\1", text)
    text = re.sub(r"[{}$]", "", text)
    return " ".join(text.split())


def cells_of(row):
    cells = []
    for raw in split_top(row, "&"):
        span = re.match(r"\s*\\multicolumn\{(\d+)\}", raw)
        cells += [clean(raw)] * (int(span[1]) if span else 1)
    return cells


def tables(tex):
    """Yield (caption, header cells, rows) for every captioned table."""
    tex = re.sub(r"(?<!\\)%.*", "", tex)
    blocks = re.finditer(r"\\begin\{(longtable|table)\}(.*?)\\end\{\1\}", tex, re.S)
    for block in blocks:
        kind, body = block[1], block[2]
        found = re.search(r"\\caption(?![a-zA-Z*])", body)
        if not found:
            continue
        caption, end = argument(body, found.end())
        body = body[end:]
        if kind == "table":
            inner = re.search(r"\\begin\{tabular\}", body)
            if not inner:
                continue
            _, end = argument(body, inner.end())
            body = body[end:].split(r"\end{tabular}")[0]
        elif r"\endfirsthead" in body:
            head, body = body.split(r"\endfirsthead", 1)
            last = max((body.rfind(m) + len(m) for m in (r"\endhead", r"\endfoot", r"\endlastfoot") if m in body), default=0)
            body = head + "\n" + body[last:]
        body = re.sub(r"\\noalign\s*\{(?:[^{}]|\{[^{}]*\})*\}", "", body)
        body = re.sub(r"\\(?:cline\{[^}]*\}|(?:hline|newpage|pagebreak|nopagebreak)(?![a-zA-Z]))", "", body)
        header, rows, section = [], [], ""
        for raw in split_top(body, r"\\"):
            raw = re.sub(r"^\s*\*?\s*(?:\[[\d.]+[a-z]+\])?", "", raw)
            filled = [c for c in split_top(raw, "&") if clean(c)]
            if not filled:
                continue
            cells = cells_of(raw)
            if len(split_top(raw, "&")) == 1 and len(cells) > 1:
                section = cells[0]  # a sub-heading across the whole table
            elif not rows and all(r"\textbf" in c for c in filled):
                header = [" ".join(p for p in pair if p) for pair in
                          zip(header + [""] * (len(cells) - len(header)), cells)] if header else cells
            else:
                rows.append((section, cells))
        yield clean(caption), header, rows


def number(text):
    found = NUMBER.match(text.strip())
    if not found:
        return None
    power = int(found[2] or found[3] or 0)
    return float(found[1].replace(",", "")) * 10 ** power, found[4].strip()


def read_values(tex):
    """List every table cell as table / row / column / value, with unique names."""
    result, seen_tables = [], {}
    for caption, header, rows in tables(tex):
        seen_tables[caption] = seen_tables.get(caption, 0) + 1
        if seen_tables[caption] > 1:
            caption += f" ({seen_tables[caption]})"
        sections, rows = [s for s, _ in rows], [r for _, r in rows]
        width = max([len(header)] + [len(r) for r in rows])
        header = [h or ("Value" if width == 2 else f"Column {i + 1}") for i, h in enumerate(header + [""] * (width - len(header)))]
        header = [h if header.index(h) == i else f"{h} ({header[:i + 1].count(h)})" for i, h in enumerate(header)]
        rows = [r + [""] * (width - len(r)) for r in rows]
        for above, row in zip(rows, rows[1:]):
            if not row[0]:  # a merged cell continues downwards
                row[0] = above[0]
        # Name rows by the first column, adding more text columns only while names repeat.
        named = 1
        while (named < width - 1 and len({(s, *r[:named]) for s, r in zip(sections, rows)}) < len(rows)
               and not any(re.match(r"[-+]?\.?\d", r[named]) for r in rows)):
            named += 1
        used = {}
        for section, row in zip(sections, rows):
            label = " / ".join(c for c in (section, *row[:named]) if c)
            used[label] = used.get(label, 0) + 1
            if used[label] > 1:
                label += f" #{used[label]}"
            for column, value in zip(header[named:], row[named:]):
                if value and value != "-":
                    result.append(dict(zip(FIELDS, (caption, label, column, value))))
    return result


def key(row):
    return tuple(" ".join((row.get(f) or "").split()).lower() for f in FIELDS[:3])


def compare(expected, actual):
    found, results = {key(r): r["value"] for r in actual}, []
    for row in expected:
        want, got = row["value"].strip(), found.get(key(row))
        limit = float(row.get("tolerance_percent") or DEFAULT_TOLERANCE)
        if got is None:
            ok, note = False, "not found in the PDF"
        else:
            a, b = number(want), number(got)
            if a and b and (not a[1] or a[1] == b[1]):
                gap = abs(b[0] - a[0])
                ok = gap <= abs(a[0]) * limit / 100 + 1e-9
                note = f"{gap / abs(a[0]):.1%} off" if a[0] else f"{gap:g} off"
            else:
                ok, note = " ".join(want.split()).lower() == " ".join(got.split()).lower(), "text"
        results.append({**{f: row[f] for f in FIELDS[:3]}, "expected": want, "got": got or "", "ok": ok, "note": note})
    return results


def read_osi(path):
    import yaml
    data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    return data if isinstance(data, dict) else {}


def check(osi, out):
    """Check one finished run and write result.json. The verdict is given in report()."""
    run_file = out / "run.json"
    result = json.loads(run_file.read_text(encoding="utf-8")) if run_file.exists() else {
        "outcome": "crashed", "checks": [], "messages": [], "seconds": {}}
    tex, pdf, expected_file = out / f"{osi.stem}.tex", out / f"{osi.stem}.pdf", osi.with_suffix(".expected.csv")
    actual = read_values(tex.read_text(encoding="utf-8")) if tex.exists() else []
    findings, numbers = [], {}
    if actual:
        import report_checks
        with open(out / f"{osi.stem}-values.csv", "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, FIELDS)
            writer.writeheader()
            writer.writerows(actual)
        findings, numbers = report_checks.run(actual, read_osi(osi), pdf if pdf.exists() else None)
    findings += [{"group": "App run", "check": c["check"], "where": "Desktop", "passed": c["passed"], "detail": c["detail"]}
                 for c in result.pop("checks")]
    expected = read_csv(expected_file)
    reject = [r for r in expected if r["table"].strip().lower() == "outcome"]
    groups = {}
    for f in findings:
        good, total = groups.get(f["group"], (0, 0))
        groups[f["group"]] = (good + f["passed"], total + 1)
    summary = {k: next((r["value"] for r in actual if r["row"].lower().startswith(k)), "")
               for k in ("overall design status", "overall utilization ratio")}
    result.update(name=osi.stem, wanted=reject[0]["value"].strip().lower() if reject else "completed", numbers=numbers,
                  compared=compare([r for r in expected if r not in reject], actual) if actual else [], read=len(actual),
                  groups=groups, problems=[f for f in findings if not f["passed"]],
                  design=" ".join(v for v in summary.values() if v))
    (out / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"{result['outcome']}: {len(actual)} values read, {sum(f['passed'] for f in findings)}/{len(findings)} checks passed, "
          f"{sum(c['ok'] for c in result['compared'])}/{len(result['compared'])} expected values match")
    for f in result["problems"]:
        print(f"  {f['check']} | {f['where']} | {f['detail']}")


def read_csv(path):
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [r for r in csv.DictReader(f) if (r.get("value") or "").strip()]


def changes(before, after):
    """List every value that differs between two reports."""
    old, new = {key(r): r for r in before}, {key(r): r for r in after}
    result = []
    for k in [*new, *(k for k in old if k not in new)]:
        a, b = old.get(k, {}).get("value", ""), new.get(k, {}).get("value", "")
        if a == b:
            continue
        x, y = number(a), number(b)
        percent = (y[0] - x[0]) / abs(x[0]) * 100 if x and y and x[0] else None
        result.append({**{f: (new.get(k) or old[k])[f] for f in FIELDS[:3]}, "before": a, "after": b,
                       "change_percent": "" if percent is None else f"{percent:.2f}"})
    return result


def changed_figures(before, after):
    """Names of figures where at least 1% of the picture differs."""
    from PIL import Image, ImageChops
    result = []
    for new in sorted(after.glob("*.png")):
        old = before / new.name
        if not old.exists():
            result.append(f"{new.stem} (new)")
            continue
        a, b = Image.open(old).convert("RGB"), Image.open(new).convert("RGB")
        if a.size != b.size:
            result.append(f"{new.stem} (size {a.width}x{a.height} to {b.width}x{b.height})")
            continue
        mask = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > 30 else 0)
        share = mask.histogram()[255] / (a.width * a.height)
        if share >= 0.01:
            result.append(f"{new.stem} ({share:.0%})")
    return result


def identity(problem):
    # Page numbers move when a report grows, so they are not part of a problem's name.
    return problem["check"], re.sub(r"\s*\(?page \d+\)?", "", problem["where"], flags=re.I)


def new_problems(before, after):
    left, new, known = {}, [], []
    for p in before:
        left[identity(p)] = left.get(identity(p), 0) + 1
    for p in after:
        if left.get(identity(p), 0) > 0:
            left[identity(p)] -= 1
            known.append(p)
        else:
            new.append(p)
    return new, known


def verdict(r, base):
    """Return the status, the new problems and the problems the base branch already has."""
    if r["outcome"] != r["wanted"]:
        return "fail", [] if r["wanted"] == "rejected" else r["problems"], []
    if any(not c["ok"] for c in r["compared"]):
        return "fail", *(new_problems(base["problems"], r["problems"]) if base else (r["problems"], []))
    if not r["problems"]:
        return "pass", [], []
    if not base or base["outcome"] != "completed":
        return "review", r["problems"], []
    new, known = new_problems(base["problems"], r["problems"])
    return ("fail" if new else "pass"), new, known


def cell(text, limit=200):
    # Results come from a run of the PR's code, so nothing in them may act as markup or mention people.
    text = " ".join(str(text).split())[:limit]
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace("@", "@\u200b")
    return re.sub(r"([|`*_\[\]\\])", r"\\\1", text)


def grid(header, rows):
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header), *("| " + " | ".join(r) + " |" for r in rows)]


def folded(title, lines):
    return ["", f"<details><summary>{title}</summary>", "", *lines, "", "</details>"]


def grouped(problems):
    """One line per kind of problem, with the first examples."""
    kinds = {}
    for p in problems:
        kinds.setdefault((p["group"], p["check"]), []).append(p)
    return [[cell(group), cell(check), str(len(found)),
             "<br>".join(f"{cell(p['where'], 110)}: {cell(p['detail'], 160)}" for p in found[:3]) + ("<br>..." if len(found) > 3 else "")]
            for (group, check), found in kinds.items()]


def ai_lines(folder):
    reviews = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.rglob("ai-*.json"))]
    lines, models = [], set()
    for a in reviews:
        models |= {a["model"]} if a.get("model") else set()
        lines += [f"**{cell(a['name'])}**: {cell(a.get('error') or a.get('summary'), 900)}", ""]
        if a.get("points"):
            lines += grid(["Kind", "Where", "What to check", "Confidence"],
                          [[cell(p["kind"]), cell(p["where"], 120), cell(p["finding"], 500), cell(p["confidence"])] for p in a["points"][:15]]) + [""]
    if lines:
        lines += ["Advice only, it can be wrong and never changes Pass or Fail." + (f" Model: {cell(', '.join(sorted(models)))}." if models else "")]
    return lines


def report(folder, comment):
    from report_checks import GROUPS
    env = os.environ.get
    artifacts = {a["name"]: a["id"] for a in json.loads(env("ARTIFACTS") or "[]")}
    found = {p.parent.name: (json.loads(p.read_text(encoding="utf-8")), p.parent) for p in folder.rglob("result.json")}
    names = json.loads(env("CASES") or "[]") or sorted(n[4:] for n in found if n.startswith("pdf-"))
    run = f"{env('GITHUB_SERVER_URL', '')}/{env('GITHUB_REPOSITORY', '')}/actions/runs/{env('GITHUB_RUN_ID', '')}"
    code = lambda text: "`" + re.sub(r"[^\w./-]", "", text) + "`"
    base_name = code(env("BASE_NAME") or "base")
    missing = {"outcome": "did not start", "wanted": "completed", "compared": [], "problems": [], "messages": [],
               "seconds": {}, "design": "", "groups": {}, "numbers": {}, "read": 0}
    icons = {"pass": "✅ Pass", "fail": "❌ Fail", "review": "⚠️ Review"}
    minutes = lambda r, k: f"{r['seconds'][k] / 60:.1f}" if r and r["seconds"].get(k) else "-"
    count, totals, all_known, all_fixed = dict.fromkeys(icons, 0), {}, [], []
    overview, matrix, details, moved, seconds, read = [], [], [], [], 0, 0
    compare_dir = comment.parent / "comparison"
    compare_dir.mkdir(exist_ok=True)
    for name in names:
        r, place = found.get(f"pdf-{name}", (missing, None))
        base, base_place = found.get(f"base-{name}", (None, None))
        status, new, known = verdict(r, base)
        count[status] += 1
        all_known += [{**p, "where": f"{name}: {p['where']}"} for p in known]
        fixed = new_problems(r["problems"], base["problems"])[0] if base and base["read"] and r["read"] else []
        all_fixed += [{**p, "where": f"{name}: {p['where']}"} for p in fixed]
        seconds += sum(r["seconds"].values())
        read += r["read"]
        both = base and base["read"] and r["read"]
        diff = changes(read_csv(base_place / f"{name}-values.csv"), read_csv(place / f"{name}-values.csv")) if both else []
        pictures = changed_figures(base_place / "figures", place / "figures") if both else []
        if diff:
            with open(compare_dir / f"{name}-changes.csv", "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, [*FIELDS[:3], "before", "after", "change_percent"])
                writer.writeheader()
                writer.writerows(diff)
        files = (("PDF", f"{name}.pdf"), (".tex", f"{name}.tex"), ("Values", f"{name}-values.csv"), ("All (zip)", f"pdf-{name}"),
                 ("Before (zip)", f"base-{name}"))
        link = " · ".join(f"[{label}]({run}/artifacts/{artifacts[file]})" for label, file in files if file in artifacts) or "none"
        design = cell(r["design"]) or ("Rejected, as expected" if r["outcome"] == r["wanted"] == "rejected" else cell(r["outcome"]))
        if base and base["design"] != r["design"]:
            design = f"{cell(base['design']) or cell(base['outcome'])} → {design}"
        overview.append([cell(name), icons[status], design, str(len(diff)) if both else "-", str(len(new)), str(len(fixed)), str(len(known)),
                         minutes(r, "design") + (f" ({minutes(base, 'design')})" if base else ""), minutes(r, "report"),
                         str(r["numbers"].get("pages", "-")), link])
        good = sum(c["ok"] for c in r["compared"])
        scores = {"Expected values": (good, len(r["compared"])), "App run": r["groups"].get("App run", (0, 0)),
                  **{g: r["groups"].get(g, (0, 0)) for g in GROUPS}}
        for g, (a, b) in scores.items():
            totals[g] = [x + y for x, y in zip(totals.get(g, (0, 0)), (a, b))]
        matrix.append([cell(name), *("-" if not b else f"{'✅' if a == b else '⚠️'} {a}/{b}" for a, b in scores.values())])

        problems = []
        if r["outcome"] != r["wanted"]:
            problems.append(f"- Run **{cell(r['outcome'])}**, expected **{cell(r['wanted'])}**")
        if status == "fail" or r["outcome"] == "rejected":
            problems += [f"- App message: {cell(m['title'])}: {cell(m['text'])} {cell(m.get('details') or '', 400)}" for m in r["messages"]
                         if m["type"] not in ("Success", "Information")]
        if status == "review":
            problems.append(f"- {base_name} did not finish this OSI, so new and old problems cannot be separated.")
        wrong = [c for c in r["compared"] if not c["ok"]]
        if wrong:
            problems += ["", f"**Expected values that do not match ({len(wrong)})**", "", *grid(
                ["Table", "Row", "Column", "Expected", "PDF", "Note"],
                [[cell(c[k]) for k in ("table", "row", "column", "expected", "got", "note")] for c in wrong[:25]])]
        if new:
            problems += ["", f"**Problems found ({len(new)})**", "", *grid(["Area", "Check", "Count", "Where"], grouped(new)[:20])]
        if problems:
            details += ["", f"#### {icons[status]}: {cell(name)}", *problems]
        if diff or pictures:
            added, removed = sum(not d["before"] for d in diff), sum(not d["after"] for d in diff)
            tables_hit = {}
            for d in diff:
                tables_hit[d["table"]] = tables_hit.get(d["table"], 0) + 1
            biggest = sorted(diff, key=lambda d: (not d["before"] or not d["after"], -abs(float(d["change_percent"] or 0))))[:12]
            moved += [f"**{cell(name)}**: {len(diff) - added - removed} values changed, {added} added, {removed} removed" + (f". Figures that look different: {cell(', '.join(pictures), 400)}" if pictures else ""), ""]
            if diff:
                moved += ["By table: " + ", ".join(f"{cell(t, 80)} ({n})" for t, n in sorted(tables_hit.items(), key=lambda t: -t[1])[:12]), "",
                          *grid(["Table", "Row", "Column", "Before", "PR", "Change"],
                                [[*(cell(d[k], 80) for k in ("table", "row", "column", "before", "after")),
                                  f"{float(d['change_percent']):+.1f}%" if d["change_percent"] else "-"] for d in biggest]), ""]
    failed, review = count["fail"], count["review"]
    done = sum(b for _, b in totals.values())
    text = [f"## {'❌' if failed else '⚠️' if review else '✅'} PDF test: {count['pass']} of {len(names)} OSI files passed", "",
            f"**{len(names)}** OSIs run · **{failed}** failed · **{review}** to review · **{read:,}** values read · "
            f"**{sum(a for a, _ in totals.values()):,} of {done:,}** checks passed · **{seconds / 60:.0f} min** of app time", "",
            f"Each OSI is opened, designed and saved as PDF in the Desktop app, once with this PR and once with {base_name}.", "",
            *grid(["OSI", "Result", "Design in PDF", "Values changed", "New problems", "Fixed", "Still there", "Design min (before)",
                   "PDF min", "Pages", "Files"], overview), "",
            "### Checks", "", *grid(["OSI", *totals], [*matrix, ["**All**", *(f"{a}/{b}" if b else "-" for a, b in totals.values())]]), *details]
    if all_fixed:
        text += folded(f"Problems this PR fixes ({len(all_fixed)})",
                       grid(["Area", "Check", "Count", "Before this PR"], grouped(all_fixed)))
    if moved:
        text += folded(f"What this PR changes in the PDFs ({len(names)} OSIs, largest changes first)", [*moved, "Every change: COMPARISON_LINK"])
    if all_known:
        text += folded(f"Problems already there before this PR ({len(all_known)}, they do not fail it)",
                       grid(["Area", "Check", "Count", "Examples"], grouped(all_known)))
    if (ai := ai_lines(folder)):
        text += ["", "### AI review", "", *ai]
    text += ["", f"Core `{env('CORE_SHA', '')[:8]}` against `{env('BASE_SHA', '')[:8]}` · Desktop {code(env('DESKTOP_REF', ''))} · [Full log]({run})"]
    text = "\n".join(text)
    if len(text) > 60000:
        text = text[:59000].rsplit("\n", 1)[0] + f"\n\n</details>\n\nThe rest is in the [full log]({run})."
    comment.write_text(text, encoding="utf-8")
    return failed == 0


if __name__ == "__main__":
    action, first, second = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    if action == "check":
        check(first, second)
    else:
        sys.exit(0 if report(first, second) else 1)

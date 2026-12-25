"""Read every table value from a report, compare with expected values, write the PR comment.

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


def check(osi, out):
    run_file = out / "run.json"
    result = json.loads(run_file.read_text(encoding="utf-8")) if run_file.exists() else {
        "outcome": "crashed", "checks": [], "messages": [], "seconds": {}}
    tex, expected_file = out / f"{osi.stem}.tex", osi.with_suffix(".expected.csv")
    actual = read_values(tex.read_text(encoding="utf-8")) if tex.exists() else []
    if actual:
        with open(out / f"{osi.stem}-values.csv", "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, FIELDS)
            writer.writeheader()
            writer.writerows(actual)
    expected = []
    if expected_file.exists():
        with open(expected_file, newline="", encoding="utf-8-sig") as f:
            expected = [r for r in csv.DictReader(f) if (r.get("value") or "").strip()]
    reject = [r for r in expected if r["table"].strip().lower() == "outcome"]
    wanted = reject[0]["value"].strip().lower() if reject else "completed"
    compared = compare([r for r in expected if r not in reject], actual) if actual else []
    ran = result["outcome"] == wanted and (wanted == "rejected" or (actual and all(c["passed"] for c in result["checks"])))
    if not ran or any(not c["ok"] for c in compared):
        status = "fail"
    else:
        status = "pass" if expected else "no expected values"
    summary = {k: next((r["value"] for r in actual if r["row"].lower().startswith(k)), "")
               for k in ("overall design status", "overall utilization ratio")}
    result.update(name=osi.stem, status=status, wanted=wanted, compared=compared, read=len(actual),
                  design=" ".join(v for v in summary.values() if v))
    (out / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"{status.upper()}: {len(actual)} values read, {sum(c['ok'] for c in compared)}/{len(compared)} expected values match")
    return status != "fail"


def report(folder, comment):
    env = os.environ.get
    artifacts = {a["name"]: a["id"] for a in json.loads(env("ARTIFACTS") or "[]")}
    results = {r["name"]: r for r in (json.loads(p.read_text(encoding="utf-8")) for p in folder.rglob("result.json"))}
    names = json.loads(env("CASES") or "[]") or sorted(results)
    run = f"{env('GITHUB_SERVER_URL', '')}/{env('GITHUB_REPOSITORY', '')}/actions/runs/{env('GITHUB_RUN_ID', '')}"
    cell = lambda text: str(text).replace("|", "\\|").replace("\n", " ").replace("@", "@\u200b")[:200]
    icons = {"pass": "✅ Pass", "fail": "❌ Fail", "no expected values": "⚪ No expected values"}
    lines, details, count = [], [], {"pass": 0, "fail": 0, "no expected values": 0}
    for name in names:
        r = results.get(name) or {"status": "fail", "outcome": "did not start", "wanted": "completed",
                                  "compared": [], "checks": [], "messages": [], "seconds": {}, "design": ""}
        count[r["status"]] += 1
        good = sum(c["ok"] for c in r["compared"])
        spent = r["seconds"]
        files = (("PDF", f"{name}.pdf"), (".tex", f"{name}.tex"), ("Values", f"{name}-values.csv"), ("All (zip)", f"pdf-{name}"))
        link = " · ".join(f"[{label}]({run}/artifacts/{artifacts[file]})" for label, file in files if file in artifacts) or "none"
        lines.append(f"| {cell(name)} | {icons[r['status']]} | {good}/{len(r['compared'])} | {cell(r['design']) or '-'} | "
                     f"{spent.get('design', 0) / 60:.1f} min | {spent.get('report', 0) / 60:.1f} min | {link} |")
        problems = []
        if r["outcome"] != r["wanted"]:
            problems.append(f"- Run **{r['outcome']}**, expected **{r['wanted']}**")
        problems += [f"- {cell(c['check'])}: {cell(c['detail'])}" for c in r["checks"] if not c["passed"]]
        if r["status"] == "fail" or r["outcome"] == "rejected":
            problems += [f"- App message: {cell(m['title'])}: {cell(m['text'])}" for m in r["messages"]
                         if m["type"] not in ("Success", "Information")]
        wrong = [c for c in r["compared"] if not c["ok"]]
        if wrong:
            problems += ["", "| Table | Row | Column | Expected | PDF | Note |", "|---|---|---|---|---|---|"]
            problems += ["| " + " | ".join(cell(c[k]) for k in ("table", "row", "column", "expected", "got", "note")) + " |"
                         for c in wrong[:40]]
            if len(wrong) > 40:
                problems.append(f"\n{len(wrong) - 40} more are in result.json.")
        if problems:
            details += ["", f"#### {cell(name)}", *problems]
    text = "\n".join([
        f"## PDF test: {count['pass']} passed, {count['fail']} failed, {count['no expected values']} without expected values", "",
        f"{len(names)} OSI file(s) run in the Desktop app.", "",
        "| OSI | Result | Values matched | Design in PDF | Design time | PDF time | Files |",
        "|---|---|---|---|---|---|---|", *lines, *details, "",
        f"Core `{env('CORE_SHA', '')[:8]}` · Desktop `{env('DESKTOP_REF', '')}` · [Full log]({run})"])
    comment.write_text(text[:60000], encoding="utf-8")
    return count["fail"] == 0


if __name__ == "__main__":
    action, first, second = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    sys.exit(0 if (check if action == "check" else report)(first, second) else 1)

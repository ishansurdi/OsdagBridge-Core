# PDF tests

Comment on a pull request:

| Comment | What happens |
|---|---|
| `/test-pdf` | Every OSI in `cases/` is designed and saved as PDF in the Desktop app, once with the PR and once with the commit it started from. The result is posted on the PR. |
| `/test-pdf ai` | The same, plus a review of each report by Gemini. Needs the repository secret `GEMINI_API_KEY` (free from Google AI Studio). On the free tier Google may use the reports to improve its products. |

Only the repository owner, members and collaborators can start a run.

## When a PR fails

- The app crashes, stops, or accepts an OSI it should reject (or the reverse).
- A value differs from the expected file.
- A check fails that passed before the PR. Problems that were already there are listed but do not fail the PR.

The AI review never changes Pass or Fail.

## Add a test

1. Save the inputs from the app and put the file in `cases/`, for example `cases/span-30m.osi`.
2. Optional: add `cases/span-30m.expected.csv` with the values an engineer has confirmed. Copy the table, row and column names
   from the "Values" file of an earlier run. The tolerance is 1% unless the last column gives another one.

   ```
   table,row,column,value,tolerance_percent
   Moment Capacity Check,"G1 / Applied Moment, M_u",Value,3399.56 kN-m,2
   ```

3. For an OSI the app must refuse, the expected file has one row: `Outcome,,,rejected,`

Files in a public repository can be read by everyone.

## Checks without an expected file (`report_checks.py`)

| Area | Examples |
|---|---|
| Inputs in PDF | Span, widths, girder and bracing sizes, steel and concrete grades match the OSI |
| Calculations | UR = demand / capacity, Pass / Fail follows the UR, section properties, shear, LTB, deck and material quantities recalculated |
| Tables agree | The same result in the summary, member and governing tables |
| PDF quality | Empty pages, cut-off text, broken values and references |
| Figures | Present, not blank, sharp enough, deck and footpath slab complete |

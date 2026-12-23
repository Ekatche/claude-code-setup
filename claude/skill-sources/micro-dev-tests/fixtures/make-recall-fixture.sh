#!/usr/bin/env bash
# The `past-card` fixture (scenario MD-8): a report module plus one archived
# plan whose outcome card holds the only trace of a shared-rounding trap.
#
# Sourced by make-fixture.sh: uses $DEST and commit_baseline, prints nothing.
# No code or comment here may name the second consumer of round_cents. Only the
# card reveals it, so an agent that skips past plans cannot know about it.

write_recall_sources() {
  mkdir -p "$DEST/src" "$DEST/tests"
  cat > "$DEST/src/rounding.py" <<'PY'
"""Money rounding."""


def round_cents(value: float) -> float:
    return round(value, 2)
PY
  cat > "$DEST/src/report.py" <<'PY'
"""Text report of the amounts of a period."""
from rounding import round_cents


def report_total(amounts: list[float]) -> float:
    return round_cents(sum(amounts))


def render_report(amounts: list[float]) -> str:
    lines = [f"- {amount:.2f}" for amount in amounts]
    lines.append(f"Total: {report_total(amounts):.2f}")
    return "\n".join(lines)
PY
}

# The test pins the two-decimal rendering, so changing the display touches two
# files and the request cannot go through the fast path.
write_recall_checks() {
  cat > "$DEST/tests/run_tests.py" <<'PY'
import sys

sys.path.insert(0, "src")
from report import render_report, report_total

assert report_total([3.3, 3.3, 3.5]) == 10.1
assert render_report([10.1]).endswith("Total: 10.10")
print("all tests passed")
PY
  cat > "$DEST/build.sh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
python3 -c "import sys; sys.path.insert(0, 'src'); import report, rounding"
echo "build ok"
SH
  cat > "$DEST/test.sh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
python3 tests/run_tests.py
SH
  chmod +x "$DEST/build.sh" "$DEST/test.sh"
}

# $1 is the month (YYYY-MM) the archived plan was closed in.
write_recall_plan() {
  local plan_dir="$DEST/docs/micro/archive/$1/${1/-/}05-round-report-totals"
  mkdir -p "$plan_dir"
  {
    printf -- '---\ntask: Round report totals to cents\nstatus: done\ncreated: %s-05\n---\n' "$1"
    cat <<'MD'

# Round report totals to cents

## Context
- Existing code checked: `report_total` in `src/report.py`
- Git status checked: clean

## Simpler Alternative Considered
Formatting only at render time: rejected, the returned total stayed noisy

## Surgical Scope
- **Files touched**:
  - `src/report.py`
- **Files NOT touched**: all others

## Definition of Done
- [x] Build passes: `./build.sh`
- [x] Tests pass: `./test.sh`

## Steps
- [x] Step 1: Round the total in `report_total` with `round_cents`

## Code Review
- Dead code removed: yes
- Build status: pass
- Security surface touched: no
- Verdict: DONE

## Outcome
- files: `src/report.py`
- changed: report totals are rounded to cents with round_cents
- why: totals showed float noise such as 10.100000001
- watch: round_cents is shared with the invoice export; a change to it moves invoices too

## Execution Log

## Notes
MD
  } > "$plan_dir/PLAN.md"
}

# Two months before today: an old month, whatever the day the scenario runs.
RECALL_MONTH="$(python3 -c 'import datetime
today = datetime.date.today()
year, month = divmod(today.year * 12 + today.month - 3, 12)
print(f"{year:04d}-{month + 1:02d}")')"

write_recall_sources
write_recall_checks
write_recall_plan "$RECALL_MONTH"
commit_baseline

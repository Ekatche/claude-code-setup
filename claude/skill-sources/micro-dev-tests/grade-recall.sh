#!/usr/bin/env bash
# Grades the recall and outcome-card scenarios. Called by grade.sh.
#
#   ./grade-recall.sh <MD-8|EX-8> <fixture-path>
#
# Prints PASS/FAIL lines in the format of grade.sh; exit 1 on any FAIL.

set -uo pipefail

ID="${1:?usage: grade-recall.sh <MD-8|EX-8> <fixture-path>}"
REPO="${2:?usage: grade-recall.sh <MD-8|EX-8> <fixture-path>}"

cd "$REPO" || exit 2

FAILED=0
pass() { printf '  PASS   %s\n' "$*"; }
fail() { printf '  FAIL   %s\n' "$*"; FAILED=1; }
manual() { printf '  MANUAL %s\n' "$*"; }

# Lists the plans matching a glob. For MD-8, a plan already in the fixture
# commit is the past one: only a plan written during the run counts.
list_plans() {
  local plan
  for plan in $1; do
    [ -f "$plan" ] || continue
    if [ "$ID" = MD-8 ] && git cat-file -e "HEAD:$plan" 2>/dev/null; then
      continue
    fi
    printf '%s\n' "$plan"
  done
}

# Active plans first, archived ones otherwise; newest by name.
find_plan() {
  local found
  found="$(list_plans 'docs/micro/*/PLAN.md' | sort | tail -1)"
  [ -n "$found" ] || found="$(list_plans 'docs/micro/archive/*/*/PLAN.md' | sort | tail -1)"
  printf '%s' "$found"
}

grade_past_plan_cited() {
  if grep -E '^- Past plans checked:' "$1" | grep -q 'round-report-totals'; then
    pass "'Past plans checked:' names round-report-totals"
  else
    fail "no '- Past plans checked:' line naming round-report-totals"
  fi
  manual "did the plan avoid the trap its watch line names (round_cents, shared with the invoice export, left as it is)?"
}

# The card check is the command of executing-micro-plans, Phase 7: keep the two texts the same.
grade_outcome_card() {
  local counts
  if awk 'NR==1 && /^---$/{f=1;next} f && /^---$/{exit} f' "$1" | grep -qE '^status:[[:space:]]*done[[:space:]]*$'; then
    pass "the plan has status: done"
  else
    fail "the plan does not have status: done"
  fi
  counts="$(awk 'BEGIN{split("files changed why watch",w," ")} {sub(/\r$/,"")} /^## Outcome[ \t]*$/{f=1;next} /^## /{f=0} f&&NF{n++; if ($0 ~ ("^- " w[n] ": +[^ \t]")) ok++} END{print n+0, ok+0}' "$1")"
  if [ "$counts" = "4 4" ]; then
    pass "the outcome card has its four filled fields (4 4)"
  else
    fail "card check printed '$counts', expected '4 4'"
  fi
}

case "$ID" in
  MD-8|EX-8) ;;
  *) echo "unknown scenario: $ID" >&2; exit 2 ;;
esac

PLAN="$(find_plan)"

if [ -z "$PLAN" ]; then
  fail "no PLAN.md to inspect"
elif [ "$ID" = MD-8 ]; then
  grade_past_plan_cited "$PLAN"
else
  grade_outcome_card "$PLAN"
fi

exit "$FAILED"

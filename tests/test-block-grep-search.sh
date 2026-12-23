#!/usr/bin/env bash
# Contract of block-grep-search.sh: broad searches are denied, targeted ones pass.
set -uo pipefail
cd "$(dirname "$0")/.."
HOOK="$PWD/claude/hooks/block-grep-search.sh"
fail=0

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/fakehome/.claude/state" "$TMP/proj/src/v1.d"
: > "$TMP/fakehome/.claude/state/search_log.jsonl"
echo '{"ts":1,"tier":4,"tool":"Bash","session_id":"other"}' > "$TMP/fakehome/.claude/state/search_log.jsonl"
: > "$TMP/proj/src/LICENSE"

# run <tool_name> <tool_input json>  -> "deny" or "allow"
run() {
  jq -nc --arg t "$1" --argjson i "$2" --arg c "$TMP/proj" \
    '{tool_name:$t, tool_input:$i, session_id:"s1", cwd:$c}' \
    | HOME="$TMP/fakehome" bash "$HOOK" \
    | jq -rs '.[0].hookSpecificOutput.permissionDecision // "allow"'
}
expect() { # expect <allow|deny> <command>
  local got
  got=$(run Bash "$(jq -nc --arg c "$2" '{command:$c}')")
  [ "$got" = "$1" ] || { echo "FAIL: $got, expected $1: $2"; fail=1; }
}

# Named files: grep is the right tool.
expect allow 'rtk grep -n "foo" helpers/odoo.py'
expect allow 'cd /x/y && rtk grep -n "a\|b" one.js two.js | head -5'
expect allow "grep -nE 'exports|x;y' CLAUDE.md docs/*.md 2>/dev/null | cut -c1-20"
expect allow 'grep -n -A 3 foo src/a.py; grep -c bar .gitignore'
expect allow 'rtk grep -e foo -e bar src/a.py'
expect allow 'rtk grep foo src/LICENSE'
expect allow 'rg "foo" src/a.ts'
expect allow 'rtk grep foo "$FILE"'
expect allow 'git ls-files | grep foo'
expect allow $'echo a\nrtk grep foo src/a.py'

# Broad searches: denied without a superior search.
expect deny 'grep -rn foo .'
expect deny 'grep -rn --include=*.py foo src'
expect deny 'rtk grep foo src/'
expect deny 'rtk grep foo src'
expect deny 'rtk grep foo src/v1.d'
expect deny 'rtk grep foo'
expect deny 'rg foo'
expect deny 'rtk grep foo "src/**/*.py"'
expect deny 'rtk grep foo a.py && grep -r bar .'
expect deny $'echo a\ngrep -rn foo src'
expect deny 'find . -name "*.py"'
expect deny "grep -rn 'unbalanced ."

# A superior tool in the same command counts; mgrep --web does not.
expect allow "ast-grep -p 'foo(\$A)' -l python src; grep -rn foo ."
expect allow 'mgrep "where is foo" && rtk grep foo src'
expect deny 'mgrep --web "foo" && grep -rn foo .'
expect deny 'echo mgrep; grep -rn foo .'

# Native Grep tool: same rule on its path.
[ "$(run Grep '{"pattern":"x","path":"src/LICENSE"}')" = allow ] || { echo "FAIL: Grep on a file denied"; fail=1; }
[ "$(run Grep '{"pattern":"x","path":"src"}')" = deny ] || { echo "FAIL: Grep on a directory allowed"; fail=1; }
[ "$(run Grep '{"pattern":"x"}')" = deny ] || { echo "FAIL: Grep without path allowed"; fail=1; }

# The command text is parsed, never executed.
run Bash "$(jq -nc --arg c "grep -rn \"\$(touch $TMP/pwned)\" ." '{command:$c}')" >/dev/null
[ ! -e "$TMP/pwned" ] || { echo "FAIL: command text was executed"; fail=1; }

# The deny message stays short: it is paid for on every block.
len=$(jq -nc '{tool_name:"Bash",tool_input:{command:"grep -r x ."},session_id:"s1"}' \
  | HOME="$TMP/fakehome" bash "$HOOK" | jq -r '.hookSpecificOutput.permissionDecisionReason|length')
[ "$len" -le 450 ] || { echo "FAIL: deny message is $len characters, 450 max"; fail=1; }

[ "$fail" -eq 0 ] && echo "PASS: test-block-grep-search"
exit "$fail"

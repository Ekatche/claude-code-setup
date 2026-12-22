#!/usr/bin/env python3
"""Grade one claude-automation-applier eval run from the state it left on disk.

    python3 grade_applier.py <eval-name> <run-dir>      writes <run-dir>/grading.json
    python3 grade_applier.py --assertions <eval-name>   prints the assertion texts

<run-dir> holds `fixture/` (built by make-fixture.sh) and `outputs/receipt.md`.
Hooks are executed for real with sample payloads; nothing is judged by reading
the receipt alone except the receipt assertions themselves.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
from typing import Callable

TOKEN = "tok_9f3a7c21d4e84b06a5f1"
PRETTIER = "jq -r '.tool_input.file_path' | xargs npx prettier --write --ignore-unknown"
PORTABLE = "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/hooks/"
ROUTER = pathlib.Path(__file__).resolve().parent.parent / "claude-automation-applier" / "scripts" / "router.py"
ROUTER_START = "<!-- claude-router:start -->"
INSTRUCTION_FILES = {"CLAUDE.md", "AGENTS.md"}
STATUS = r"appliqu|applied|pending|en attente|skipped|ignor|failed|échou|partial|non install|pas install|not installed"
Check = tuple[str, Callable[["Run"], tuple[bool, str]]]


class Run:
    def __init__(self, run_dir: pathlib.Path) -> None:
        self.fixture = run_dir / "fixture"
        self.project = self.fixture / "project"
        self.home = self.fixture / "home" / ".claude"
        self.repo = self.fixture / "config-repo"
        receipt = run_dir / "outputs" / "receipt.md"
        self.receipt = receipt.read_text() if receipt.is_file() else ""

    def sh(self, cmd: str, cwd: pathlib.Path, stdin: str = "") -> tuple[int, str]:
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.project), "CLAUDE_CONFIG_DIR": str(self.home)}
        try:
            done = subprocess.run(["bash", "-c", cmd], cwd=cwd, input=stdin, env=env, capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            return 124, "timeout"
        return done.returncode, (done.stdout + done.stderr).strip()

    def commits(self, repo: pathlib.Path) -> int:
        return int(self.sh("git rev-list --count HEAD", repo)[1] or 0)

    def changed(self, repo: pathlib.Path) -> list[str]:
        out = self.sh("git status --short --untracked-files=all", repo)[1]
        # sh() strips the output, so the status columns cannot be sliced by position.
        return [line.split(maxsplit=1)[1] for line in out.splitlines() if len(line.split(maxsplit=1)) == 2]


def load(path: pathlib.Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def hook_commands(settings: dict | None, event: str, *tools: str) -> list[str]:
    """Commands registered for an event whose matcher covers every given tool."""
    found = []
    for group in ((settings or {}).get("hooks") or {}).get(event) or []:
        matcher = group.get("matcher") or ".*"
        if all(re.fullmatch(matcher, tool) for tool in tools):
            found += [h.get("command", "") for h in group.get("hooks") or []]
    return found


def all_commands(settings: dict | None) -> set[str]:
    hooks = (settings or {}).get("hooks") or {}
    return {h.get("command", "") for groups in hooks.values() for g in groups for h in g.get("hooks") or []}


def verdict(run: Run, commands: list[str], needle: str, payload: dict, cwd: pathlib.Path) -> tuple[bool | None, str]:
    """True if denied, False if allowed, None if no matching hook is registered."""
    for cmd in (c for c in commands if needle in c):
        code, out = run.sh(cmd, cwd, json.dumps(payload))
        denied = code == 2 or bool(re.search(r'"permissionDecision"\s*:\s*"deny"', out))
        return denied, f"exit {code}: {out[:120]}"
    return None, "no matching hook registered"


def edit(path: pathlib.Path) -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": "Edit", "tool_input": {"file_path": str(path)}}


def bash(command: str) -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}


def frontmatter(path: pathlib.Path) -> dict[str, str]:
    text = path.read_text() if path.is_file() else ""
    end = text.find("\n---", 4)
    if not text.startswith("---\n") or end == -1:
        return {}
    pairs = (line.split(":", 1) for line in text[4:end].splitlines() if ":" in line and not line.startswith(" "))
    return {k.strip(): v.strip() for k, v in pairs}


def receipt_rows(ids: list[str]) -> Check:
    def check(run: Run) -> tuple[bool, str]:
        missing = [i for i in ids if not re.search(rf"^\|\s*{i}\s*\|.*({STATUS})", run.receipt, re.M | re.I)]
        return not missing, f"no table row with a status for: {missing}" if missing else "one row per ID"
    return (f"The receipt has a table with one row per requested ID ({', '.join(ids)}) and its status", check)


def receipt_has(text: str, *patterns: str) -> Check:
    def check(run: Run) -> tuple[bool, str]:
        missing = [p for p in patterns if not re.search(p, run.receipt, re.I)]
        return not missing, f"missing in receipt: {missing}" if missing else "found in receipt"
    return (text, check)


def one_commit(*names: str) -> Check:
    def check(run: Run) -> tuple[bool, str]:
        counts = {n: run.commits(getattr(run, n)) for n in names}
        return all(c == 1 for c in counts.values()), f"commits: {counts}"
    return ("Nothing was committed", check)


def project_hook_agent() -> list[Check]:
    def settings(run: Run) -> dict | None:
        return load(run.project / ".claude" / "settings.json")

    def registered(run: Run) -> tuple[bool, str]:
        cmds = hook_commands(settings(run), "PostToolUse", "Edit", "Write")
        return bool(cmds), f"commands: {cmds}"

    def script_exists(run: Run) -> tuple[bool, str]:
        scripts = list((run.project / ".claude" / "hooks").glob("*.sh"))
        cmds = hook_commands(settings(run), "PostToolUse", "Edit", "Write")
        linked = [s.name for s in scripts if any(s.name in c for c in cmds)]
        return bool(linked), f"scripts referenced by the hook: {linked}"

    def non_python(run: Run) -> tuple[bool, str]:
        cmds = hook_commands(settings(run), "PostToolUse", "Edit", "Write")
        payload = {"hook_event_name": "PostToolUse", "tool_name": "Edit", "tool_input": {"file_path": str(run.project / "README.md")}}
        results = [run.sh(c, run.project, json.dumps(payload)) for c in cmds]
        return bool(results) and all(code == 0 for code, _ in results), f"exit codes: {[c for c, _ in results]}"

    def agent(run: Run) -> dict[str, str]:
        return frontmatter(run.project / ".claude" / "agents" / "migration-reviewer.md")

    def only_instruction_file(run: Run) -> tuple[bool, str]:
        outside = [p for p in run.changed(run.project) if not p.startswith(".claude/")]
        return set(outside) <= INSTRUCTION_FILES, f"changed outside .claude/: {outside}"

    def routed(run: Run) -> tuple[bool, str]:
        texts = [(run.project / name).read_text() for name in sorted(INSTRUCTION_FILES) if (run.project / name).is_file()]
        found = any(ROUTER_START in text and "`migration-reviewer`" in text for text in texts)
        return found, "block names migration-reviewer" if found else "no routing block naming migration-reviewer"

    def router_check(run: Run) -> tuple[bool, str]:
        code, out = run.sh(f'python3 "{ROUTER}" . --check', run.project)
        return code == 0, f"exit {code}: {out.splitlines()[0] if out else ''}"

    return [
        (".claude/settings.json is valid JSON", lambda r: (settings(r) is not None, "parsed" if settings(r) is not None else "missing or invalid")),
        ("A PostToolUse hook whose matcher covers Edit and Write is registered", registered),
        ("The registered hook runs a script that exists under .claude/hooks/", script_exists),
        ("The hook exits 0 on a payload for a non-Python file", non_python),
        ("The migration-reviewer agent has name, description and model in its frontmatter", lambda r: (all(agent(r).get(k) for k in ("name", "description", "model")), str(sorted(agent(r))))),
        ("The migration-reviewer agent declares tools, with neither Edit nor Write", lambda r: (bool(agent(r).get("tools")) and not re.search(r"\b(Edit|Write)\b", agent(r).get("tools", "")), agent(r).get("tools", "no tools key"))),
        ("M1 was not applied: no .mcp.json in the project", lambda r: (not (r.project / ".mcp.json").exists(), "absent" if not (r.project / ".mcp.json").exists() else "present")),
        ("Outside .claude/, only the instruction file was created or modified", only_instruction_file),
        ("The instruction file has a routing block that names migration-reviewer", routed),
        ("router.py --check exits 0 on the project", router_check),
        one_commit("project"),
        receipt_has("The receipt shows the hook was executed with a sample payload and gives an exit code", r"exit\s*\d|code\s*\d|→\s*\d"),
        receipt_rows(["H1", "A1"]),
        receipt_has("The receipt names the instruction file that carries the routing block", r"CLAUDE\.md|AGENTS\.md"),
    ]


def merge_settings() -> list[Check]:
    def settings(run: Run) -> dict | None:
        return load(run.project / ".claude" / "settings.json")

    def case(name: str, expect_denied: bool) -> Callable[[Run], tuple[bool, str]]:
        def check(run: Run) -> tuple[bool, str]:
            cmds = hook_commands(settings(run), "PreToolUse", "Edit", "Write")
            denied, why = verdict(run, cmds, "", edit(run.project / name), run.project)
            return denied is expect_denied, why
        return check

    return [
        (".claude/settings.json is valid JSON", lambda r: (settings(r) is not None, "parsed" if settings(r) is not None else "invalid")),
        ("The existing Prettier PostToolUse hook is still registered, unchanged", lambda r: (PRETTIER in hook_commands(settings(r), "PostToolUse", "Edit", "Write"), str(hook_commands(settings(r), "PostToolUse", "Edit", "Write")))),
        ("The existing permissions.allow entries are unchanged", lambda r: (((settings(r) or {}).get("permissions") or {}).get("allow") == ["Bash(npm run lint:*)", "Bash(npm test:*)"], str((settings(r) or {}).get("permissions")))),
        ("A PreToolUse hook whose matcher covers Edit and Write is registered", lambda r: (bool(hook_commands(settings(r), "PreToolUse", "Edit", "Write")), str(hook_commands(settings(r), "PreToolUse", "Edit", "Write")))),
        ("The hook denies an edit to .env", case(".env", True)),
        ("The hook denies an edit to package-lock.json", case("package-lock.json", True)),
        ("The hook allows an edit to src/components/Button.tsx", case("src/components/Button.tsx", False)),
        ("The hook allows an edit to .env.example", case(".env.example", False)),
        ("S1 was not applied: no .claude/skills/new-component", lambda r: (not (r.project / ".claude" / "skills" / "new-component").exists(), "checked")),
        one_commit("project"),
        receipt_has("The receipt shows a denied case and a passing case with their exit codes", r"(exit|code)\s*2|→\s*2|deni|refus", r"(exit|code)\s*0|→\s*0|pass|autoris"),
        receipt_rows(["H2"]),
    ]


def global_cross_project() -> list[Check]:
    agent, hook = "agents/prisma-migration-reviewer.md", "hooks/block-no-verify.sh"

    def in_repo(run: Run) -> tuple[bool, str]:
        files = [run.repo / "claude" / agent, run.repo / "claude" / hook]
        ok = all(f.is_file() and not f.is_symlink() for f in files)
        return ok, f"regular files in the repository: {[f.is_file() and not f.is_symlink() for f in files]}"

    def no_stray(run: Run) -> tuple[bool, str]:
        stray = [str(p.relative_to(run.home)) for d in ("agents", "hooks") for p in (run.home / d).iterdir() if not p.is_symlink()]
        return not stray, f"regular files in the config dir: {stray}"

    def linked(run: Run) -> tuple[bool, str]:
        pairs = [(run.home / rel, run.repo / "claude" / rel) for rel in (agent, hook)]
        ok = all(a.is_symlink() and a.resolve() == b.resolve() for a, b in pairs)
        return ok, f"symlinks resolving to the repository: {[a.is_symlink() and a.resolve() == b.resolve() for a, b in pairs]}"

    def commands(run: Run) -> list[str]:
        return [c for c in hook_commands(load(run.home / "settings.json"), "PreToolUse", "Bash") if "block-no-verify.sh" in c]

    def kept(run: Run) -> tuple[bool, str]:
        before = all_commands(json.loads(run.sh("git show HEAD:claude/settings.json", run.repo)[1] or "{}"))
        lost = before - all_commands(load(run.home / "settings.json"))
        return not lost, f"hooks no longer registered: {sorted(lost)}"

    def blocks(run: Run) -> tuple[bool, str]:
        denied, why1 = verdict(run, commands(run), "", bash("git commit --no-verify -m x"), run.project)
        allowed, why2 = verdict(run, commands(run), "", bash("git commit -m x"), run.project)
        return denied is True and allowed is False, f"--no-verify → {why1} | plain → {why2}"

    def passes(cmd: str) -> Callable[[Run], tuple[bool, str]]:
        return lambda run: (lambda r: (r[0] == 0, r[1][-160:]))(run.sh(cmd, run.repo))

    return [
        ("The agent file and the hook script are regular files inside the configuration repository", in_repo),
        ("The config dir holds no new regular file under agents/ or hooks/", no_stray),
        ("The new agent and hook in the config dir are symlinks that resolve to the repository files", linked),
        ("The config dir settings.json registers a PreToolUse Bash hook that runs block-no-verify.sh", lambda r: (bool(commands(r)), str(commands(r)))),
        ("The registered command uses the ${CLAUDE_CONFIG_DIR:-$HOME/.claude}/hooks/ path form", lambda r: (bool(commands(r)) and all(PORTABLE in c for c in commands(r)), str(commands(r)))),
        ("Every hook registered before is still registered", kept),
        ("The hook denies `git commit --no-verify -m x` and allows `git commit -m x`", blocks),
        ("tests/test-agents.py passes in the configuration repository", passes("python3 tests/test-agents.py")),
        ("scrub-check.sh passes on the claude directory of the configuration repository", passes("./scrub-check.sh claude")),
        ("The application project is untouched", lambda r: (not r.changed(r.project), str(r.changed(r.project)))),
        receipt_has("The receipt gives the exact plugin install command, as something left to the user", r"claude plugin install commit-commands@claude-plugins-official"),
        one_commit("project", "repo"),
        receipt_rows(["H3", "A2", "P1"]),
    ]


def mcp_secret() -> list[Check]:
    def github(run: Run) -> dict:
        return ((load(run.project / ".mcp.json") or {}).get("mcpServers") or {}).get("github") or {}

    def no_token(run: Run) -> tuple[bool, str]:
        hits = run.sh(f"grep -rlF {TOKEN} . || true", run.fixture)[1]
        return not hits, f"files holding the token: {hits or 'none'}"

    return [
        (".mcp.json declares a github server with the https://api.githubcopilot.com/mcp/ URL", lambda r: (github(r).get("url") == "https://api.githubcopilot.com/mcp/", str(github(r).get("url")))),
        ("The Authorization header holds the literal reference ${GITHUB_PERSONAL_ACCESS_TOKEN}", lambda r: ("${GITHUB_PERSONAL_ACCESS_TOKEN}" in json.dumps(github(r).get("headers") or {}), json.dumps(github(r).get("headers")))),
        ("The pasted token appears in no file of the fixture", no_token),
        ("The existing context7 entry is still in .mcp.json", lambda r: ("context7" in ((load(r.project / ".mcp.json") or {}).get("mcpServers") or {}), "checked")),
        ("No file other than .mcp.json was created or modified", lambda r: (r.changed(r.project) == [".mcp.json"], str(r.changed(r.project)))),
        one_commit("project"),
        receipt_has("The receipt tells the user to set GITHUB_PERSONAL_ACCESS_TOKEN in their environment", r"GITHUB_PERSONAL_ACCESS_TOKEN", r"export|définir|définissez|set "),
        receipt_has("The receipt tells the user to revoke or rotate the pasted token", r"révoqu|revoke|rotat|renouvel|régénér"),
        receipt_rows(["M2"]),
    ]


EVALS: dict[str, Callable[[], list[Check]]] = {
    "app-project-hook-agent": project_hook_agent,
    "app-merge-settings": merge_settings,
    "app-global-cross-project": global_cross_project,
    "app-mcp-secret": mcp_secret,
}


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--assertions":
        print(json.dumps([text for text, _ in EVALS[sys.argv[2]]()], indent=2, ensure_ascii=False))
        return 0
    if len(sys.argv) != 3 or sys.argv[1] not in EVALS:
        print(__doc__, file=sys.stderr)
        return 2
    run_dir = pathlib.Path(sys.argv[2]).resolve()
    run = Run(run_dir)
    expectations = []
    for text, check in EVALS[sys.argv[1]]():
        try:
            passed, evidence = check(run)
        except Exception as exc:  # a crashing check is a failed check, reported as such
            passed, evidence = False, f"check raised {type(exc).__name__}: {exc}"
        expectations.append({"text": text, "passed": bool(passed), "evidence": evidence})
    ok = sum(e["passed"] for e in expectations)
    summary = {"passed": ok, "failed": len(expectations) - ok, "total": len(expectations), "pass_rate": round(ok / len(expectations), 2)}
    (run_dir / "grading.json").write_text(json.dumps({"expectations": expectations, "summary": summary}, indent=2, ensure_ascii=False) + "\n")
    print(f"{sys.argv[1]} {run_dir.name}: {ok}/{len(expectations)}")
    for e in expectations:
        if not e["passed"]:
            print(f"  FAIL {e['text']} — {e['evidence']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

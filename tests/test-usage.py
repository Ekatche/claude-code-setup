#!/usr/bin/env python3
"""usage.py: which skills, agents, slash commands and shell tools the sessions used.

Each case builds a throwaway config dir with fabricated transcripts and runs
the real command line. Stdlib only, no network, no service.
"""
import contextlib
import datetime
import json
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "claude" / "skill-sources" / "claude-automation-recommender" / "scripts" / "usage.py"
# Bait value assembled at run time so that no key-like literal sits in the repo.
BAIT = "tok" + "_" + "9f3a7c21d4e84b06a5f1"
NOW = datetime.datetime.now(datetime.timezone.utc)


def stamp(days_ago: int) -> str:
    return (NOW - datetime.timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def day(days_ago: int) -> str:
    return (NOW - datetime.timedelta(days=days_ago)).strftime("%Y-%m-%d")


def tool(name, payload, cwd, days_ago=1, session="s1", sidechain=False):
    block = {"type": "tool_use", "name": name, "input": payload}
    return {"type": "assistant", "sessionId": session, "timestamp": stamp(days_ago), "cwd": str(cwd),
            "isSidechain": sidechain, "message": {"role": "assistant", "content": [block]}}


def prompt(text, cwd, days_ago=1, session="s1"):
    return {"type": "user", "sessionId": session, "timestamp": stamp(days_ago), "cwd": str(cwd),
            "isSidechain": False, "message": {"role": "user", "content": text}}


@contextlib.contextmanager
def world():
    """Yield (config dir, project alpha, project beta), all under one resolved temporary folder."""
    with tempfile.TemporaryDirectory() as tmp:
        base = pathlib.Path(os.path.realpath(tmp))
        cfg, alpha, beta = base / "config", base / "alpha", base / "beta"
        for folder in (cfg / "projects", alpha, beta):
            folder.mkdir(parents=True)
        yield cfg, alpha, beta


def write(cfg, relative, entries, extra=""):
    path = cfg / "projects" / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(entry) + "\n" for entry in entries) + extra, encoding="utf-8")


def run(cfg, *args):
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(cfg), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True, env=env, check=False)


def section(stdout: str, title: str) -> str:
    """Text of one `## <title>…` section of the report."""
    parts = stdout.split(f"\n## {title}", 1)
    assert len(parts) == 2, f"no section {title!r} in:\n{stdout}"
    return parts[1].split("\n## ", 1)[0]


def case_counts_sessions_and_last_use():
    with world() as (cfg, alpha, _):
        write(cfg, "alpha/s1.jsonl", [
            tool("Skill", {"skill": "micro-dev"}, alpha, days_ago=3),
            tool("Skill", {"skill": "micro-dev", "args": "fix"}, alpha, days_ago=1),
            tool("Agent", {"subagent_type": "debugger", "prompt": "p", "description": "d"}, alpha),
            tool("Agent", {"prompt": "p", "description": "d"}, alpha),
            prompt("<command-name>/compact</command-name>\n<command-args>focus</command-args>", alpha),
        ])
        write(cfg, "alpha/s2.jsonl", [tool("Skill", {"skill": "micro-dev"}, alpha, days_ago=2, session="s2")])
        done = run(cfg)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"micro-dev | 3 | 2 | {day(1)}" in section(done.stdout, "Skills"), done.stdout
    agents = section(done.stdout, "Agents")
    assert f"debugger | 1 | 1 | {day(1)}" in agents and f"general-purpose | 1 | 1 | {day(1)}" in agents, done.stdout
    assert f"/compact | 1 | 1 | {day(1)}" in section(done.stdout, "Slash commands"), done.stdout


def case_project_filter_follows_the_entry_cwd():
    with world() as (cfg, alpha, beta):
        (beta / "sub").mkdir()
        write(cfg, "alpha/s1.jsonl", [tool("Skill", {"skill": "adr"}, alpha)])
        write(cfg, "beta/s1.jsonl", [tool("Skill", {"skill": "cartographie"}, beta / "sub")])
        in_beta, in_alpha = run(cfg, "--project", beta), run(cfg, "--project", alpha)
    assert "cartographie | 1" in in_beta.stdout and "adr | 1" not in in_beta.stdout, in_beta.stdout
    assert "adr | 1" in in_alpha.stdout and "cartographie | 1" not in in_alpha.stdout, in_alpha.stdout


def case_window_in_days():
    with world() as (cfg, alpha, _):
        write(cfg, "alpha/s1.jsonl", [
            tool("Skill", {"skill": "old-skill"}, alpha, days_ago=40),
            tool("Skill", {"skill": "recent-skill"}, alpha, days_ago=2),
        ])
        default, wide = run(cfg), run(cfg, "--days", 60)
    assert "recent-skill | 1" in default.stdout and "old-skill" not in default.stdout, default.stdout
    assert "old-skill | 1" in wide.stdout, wide.stdout


def case_subagent_entries_are_opt_in():
    with world() as (cfg, alpha, _):
        write(cfg, "alpha/s1.jsonl", [
            tool("Skill", {"skill": "main-skill"}, alpha),
            tool("Skill", {"skill": "side-skill"}, alpha, sidechain=True),
        ])
        write(cfg, "alpha/s1/subagents/agent-1.jsonl", [tool("Skill", {"skill": "sub-skill"}, alpha, sidechain=True)])
        default, full = run(cfg), run(cfg, "--with-subagents")
    assert "main-skill | 1" in default.stdout, default.stdout
    assert "side-skill" not in default.stdout and "sub-skill" not in default.stdout, default.stdout
    assert "side-skill | 1" in full.stdout and "sub-skill | 1" in full.stdout, full.stdout


def case_installed_but_never_used():
    with world() as (cfg, alpha, _):
        for name in ("used-skill", "idle-skill"):
            (cfg / "skills" / name).mkdir(parents=True)
            (cfg / "skills" / name / "SKILL.md").write_text("---\nname: x\n---\n", encoding="utf-8")
        (cfg / "agents").mkdir()
        for name in ("debugger", "idle-agent"):
            (cfg / "agents" / f"{name}.md").write_text("---\nname: x\n---\n", encoding="utf-8")
        (alpha / ".claude" / "skills" / "local-idle").mkdir(parents=True)
        (alpha / ".claude" / "skills" / "local-idle" / "SKILL.md").write_text("---\nname: x\n---\n", encoding="utf-8")
        write(cfg, "alpha/s1.jsonl", [
            tool("Skill", {"skill": "some-plugin:used-skill"}, alpha),
            tool("Agent", {"subagent_type": "debugger", "prompt": "p"}, alpha),
        ])
        everywhere, in_alpha = run(cfg), run(cfg, "--project", alpha)
    never = section(everywhere.stdout, "Never used")
    assert "skill | idle-skill" in never and "agent | idle-agent" in never, everywhere.stdout
    assert "used-skill" not in never and "debugger" not in never and "local-idle" not in never, everywhere.stdout
    assert "skill | local-idle" in section(in_alpha.stdout, "Never used"), in_alpha.stdout


def case_shell_tools_are_reduced_to_their_head():
    commands = ["git status --short", 'git commit -m "x"', f"API_KEY={BAIT} npm run build",
                f"/opt/tools/bin/deploy {BAIT}", f"echo {BAIT}", f"{BAIT}=1",
                "cd /opt/work && git push origin main", "cd /opt/work"]
    with world() as (cfg, alpha, _):
        write(cfg, "alpha/s1.jsonl", [tool("Bash", {"command": command}, alpha) for command in commands])
        done = run(cfg)
    shell = section(done.stdout, "Shell tools")
    # `cd <dir> && <command>` counts as <command>: the directory change says nothing about the tool.
    for head in ("git status | 1", "git commit | 1", "npm run | 1", "deploy | 1", "echo | 1", "git push | 1", "cd | 1"):
        assert head in shell, done.stdout
    assert BAIT not in done.stdout + done.stderr, done.stdout


def case_no_prompt_text_argument_or_odd_name_is_printed():
    with world() as (cfg, alpha, _):
        write(cfg, "alpha/s1.jsonl", [
            prompt(f"my key is {BAIT}", alpha),
            tool("Skill", {"skill": "adr", "args": BAIT}, alpha),
            tool("Skill", {"skill": f"adr {BAIT}"}, alpha),
            tool("Agent", {"subagent_type": "debugger", "prompt": BAIT, "description": BAIT}, alpha),
            tool("Agent", {"subagent_type": f"x/{BAIT}/../y z"}, alpha),
        ])
        done = run(cfg)
    assert done.returncode == 0, done.stderr
    assert BAIT not in done.stdout + done.stderr, done.stdout
    assert "adr | 1" in done.stdout and "(invalid name) | 1" in done.stdout, done.stdout


def case_broken_line_is_reported_not_skipped_silently():
    with world() as (cfg, alpha, _):
        write(cfg, "alpha/s1.jsonl", [tool("Skill", {"skill": "adr"}, alpha)], extra="{not json\n")
        done = run(cfg)
    assert done.returncode == 0, done.stderr
    assert "adr | 1" in done.stdout, done.stdout
    assert "1 line(s) could not be parsed" in section(done.stdout, "Problems"), done.stdout


def case_no_projects_folder_exits_2():
    with tempfile.TemporaryDirectory() as tmp:
        done = run(pathlib.Path(tmp))
    assert done.returncode == 2 and "no transcripts folder" in done.stderr, (done.returncode, done.stderr)


def main() -> int:
    cases = [value for name, value in sorted(globals().items()) if name.startswith("case_")]
    failed = 0
    for case in cases:
        try:
            case()
        except Exception as err:  # noqa: BLE001 - every failure is reported, none is swallowed
            failed += 1
            print(f"FAIL: {case.__name__}: {type(err).__name__}: {str(err)[:240]}")
    if failed:
        print(f"{failed} of {len(cases)} cases failed")
        return 1
    print(f"PASS: test-usage ({len(cases)} cases)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

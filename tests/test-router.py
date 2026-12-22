#!/usr/bin/env python3
"""router.py: the routing block of a project's instruction file.

Each case builds a throwaway project, runs the real command line and checks
the exit code and the files. Stdlib only, no network, no service.
"""
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
ROUTER = ROOT / "claude" / "skill-sources" / "claude-automation-applier" / "scripts" / "router.py"
START = "<!-- claude-router:start -->"
END = "<!-- claude-router:end -->"

WHEN = "Read-only review of database migrations. Use before merging any change under migrations."
AGENT = """---
name: migration-reviewer
description: Read-only review of database migrations. Use before merging any change under migrations.
tools: Read, Glob, Grep
model: sonnet
---
You review migrations.
"""
SKILL = """---
name: new-migration
description: Create a migration | with a pipe. Second sentence.
---
Steps.
"""
COMMAND = """---
description: Run the release checklist
---
Do it.
"""


def put(project, relative, text):
    path = project / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def run(project, *flags):
    return subprocess.run(
        [sys.executable, str(ROUTER), str(project), *flags],
        capture_output=True, text=True, check=False,
    )


def full_project(project):
    put(project, ".claude/agents/migration-reviewer.md", AGENT)
    put(project, ".claude/skills/new-migration/SKILL.md", SKILL)
    put(project, ".claude/commands/release.md", COMMAND)


def case_target_keeps_file_with_markers(project):
    full_project(project)
    put(project, "CLAUDE.md", "# Project\n")
    put(project, "AGENTS.md", f"# Agents\n\n{START}\nold\n{END}\n")
    assert run(project).returncode == 0
    assert "`migration-reviewer`" in (project / "AGENTS.md").read_text()
    assert (project / "CLAUDE.md").read_text() == "# Project\n"


def case_target_agents_when_imported(project):
    full_project(project)
    put(project, "CLAUDE.md", "@AGENTS.md\n")
    put(project, "AGENTS.md", "# Agents\n")
    assert run(project).returncode == 0
    assert START in (project / "AGENTS.md").read_text()
    assert (project / "CLAUDE.md").read_text() == "@AGENTS.md\n"


def case_target_claude_when_not_imported(project):
    full_project(project)
    put(project, "CLAUDE.md", "# Project\n")
    put(project, "AGENTS.md", "# Agents\n")
    assert run(project).returncode == 0
    assert START in (project / "CLAUDE.md").read_text()
    assert (project / "AGENTS.md").read_text() == "# Agents\n"


def case_target_dot_claude_file(project):
    full_project(project)
    put(project, ".claude/CLAUDE.md", "# Project\n")
    assert run(project).returncode == 0
    assert START in (project / ".claude" / "CLAUDE.md").read_text()
    assert not (project / "CLAUDE.md").exists()


def case_target_created_when_missing(project):
    full_project(project)
    assert run(project).returncode == 0
    text = (project / "CLAUDE.md").read_text()
    assert text.startswith(START) and text.endswith(END + "\n")


def case_block_content(project):
    full_project(project)
    put(project, ".claude/agents/api-reviewer.md", AGENT.replace("migration-reviewer", "api-reviewer"))
    assert run(project).returncode == 0
    rows = [line for line in (project / "CLAUDE.md").read_text().splitlines() if line.startswith("| ")]
    assert rows[2:] == [
        f"| {WHEN} | `api-reviewer` | agent | sonnet |",
        f"| {WHEN} | `migration-reviewer` | agent | sonnet |",
        "| Create a migration \\| with a pipe. Second sentence. | `new-migration` | skill | — |",
        "| Run the release checklist | `/release` | command | — |",
    ], rows


def case_long_description_is_cut(project):
    words = " ".join(f"word{number}" for number in range(80))
    put(project, ".claude/agents/long.md", f"---\nname: long\ndescription: {words}\n---\nBody.\n")
    assert run(project).returncode == 0
    row = next(line for line in (project / "CLAUDE.md").read_text().splitlines() if "`long`" in line)
    cell = row.split(" | ")[0][2:]
    assert len(cell) <= 240 and cell.endswith("…"), cell
    assert words.startswith(cell[:-1]) and words[len(cell) - 1] == " ", cell


def case_idempotent(project):
    full_project(project)
    put(project, "CLAUDE.md", "# Project\n")
    assert run(project).returncode == 0
    first = (project / "CLAUDE.md").read_text()
    assert run(project, "--check").returncode == 0
    assert run(project).returncode == 0
    assert (project / "CLAUDE.md").read_text() == first


def case_stale_after_add_and_remove(project):
    full_project(project)
    assert run(project).returncode == 0
    put(project, ".claude/agents/api-reviewer.md", AGENT.replace("migration-reviewer", "api-reviewer"))
    added = run(project, "--check")
    assert added.returncode == 1 and "api-reviewer" in added.stdout, added.stdout
    (project / ".claude" / "agents" / "api-reviewer.md").unlink()
    (project / ".claude" / "commands" / "release.md").unlink()
    removed = run(project, "--check")
    assert removed.returncode == 1 and "/release" in removed.stdout, removed.stdout


def case_stale_when_block_missing(project):
    full_project(project)
    put(project, "CLAUDE.md", "# Project\n")
    missing = run(project, "--check")
    assert missing.returncode == 1 and "migration-reviewer" in missing.stdout
    assert (project / "CLAUDE.md").read_text() == "# Project\n"


def case_text_outside_markers_untouched(project):
    full_project(project)
    before, after = "# Project\n\nKeep  this.\n\n", "\n## Later\n\ttabbed line\n"
    put(project, "CLAUDE.md", f"{before}{START}\nold\n{END}{after}")
    assert run(project).returncode == 0
    text = (project / "CLAUDE.md").read_text()
    assert text.startswith(before + START) and text.endswith(END + after)
    put(project, "AGENTS.md", "no trailing newline")
    (project / "CLAUDE.md").write_text("@AGENTS.md\n")
    assert run(project).returncode == 0
    assert (project / "AGENTS.md").read_text().startswith("no trailing newline\n\n" + START)


def case_fail_closed_on_broken_agent(project):
    full_project(project)
    put(project, ".claude/agents/broken.md", "---\nname: broken\nno closing line\n")
    put(project, "CLAUDE.md", "# Project\n")
    result = run(project)
    assert result.returncode == 2 and "broken.md" in result.stderr, result.stderr
    assert (project / "CLAUDE.md").read_text() == "# Project\n"


def case_fail_closed_on_broken_markers(project):
    full_project(project)
    put(project, "CLAUDE.md", f"# Project\n{START}\nno end marker\n")
    result = run(project)
    assert result.returncode == 2 and "CLAUDE.md" in result.stderr, result.stderr
    assert (project / "CLAUDE.md").read_text() == f"# Project\n{START}\nno end marker\n"


def case_nothing_to_route(project):
    put(project, "CLAUDE.md", "# Project\n")
    assert run(project).returncode == 0
    assert run(project, "--check").returncode == 0
    assert (project / "CLAUDE.md").read_text() == "# Project\n"


def main():
    cases = [value for name, value in sorted(globals().items()) if name.startswith("case_")]
    failed = 0
    for case in cases:
        with tempfile.TemporaryDirectory() as directory:
            try:
                case(pathlib.Path(directory))
            except AssertionError as error:
                failed += 1
                print(f"FAIL: {case.__name__}: {error}")
    if failed:
        return 1
    print(f"PASS: test-router ({len(cases)} cases)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

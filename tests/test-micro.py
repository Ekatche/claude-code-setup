#!/usr/bin/env python3
"""micro.py: recall of past micro-dev plans, by file or by words.

Each case builds a throwaway git repository with the project under `app/` and
runs the real command line. Stdlib and git only, no network, no service.
"""
import contextlib
import datetime
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "claude" / "skill-sources" / "micro-dev" / "scripts" / "micro.py"


@contextlib.contextmanager
def world():
    """Yield the project folder `app/` of a throwaway git repository."""
    with tempfile.TemporaryDirectory() as tmp:
        base = pathlib.Path(os.path.realpath(tmp))
        app = base / "app"
        (app / "docs" / "micro").mkdir(parents=True)
        for command in (("init", "-q", "-b", "main"), ("config", "user.name", "Test"),
                        ("config", "user.email", "test@example.com")):
            subprocess.run(["git", "-C", str(base), *command], check=True, capture_output=True)
        yield app


def month(delta: int) -> str:
    """`YYYY-MM`, delta months from today (0 = this month, -3 = three months ago)."""
    today = datetime.date.today()
    year, index = divmod(today.year * 12 + today.month - 1 + delta, 12)
    return f"{year:04d}-{index + 1:02d}"


def outcome(card) -> str:
    """The four card lines of `card` = (files, changed, why, watch)."""
    files, changed, why, watch = card
    names = ", ".join(f"`{name}`" for name in files)
    return f"- files: {names}\n- changed: {changed}\n- why: {why}\n- watch: {watch}\n"


def plan(app, where, slug, *, status="done", task="Fix x", description="", card=None, scope="") -> pathlib.Path:
    """Write `docs/micro/<where>/<slug>/PLAN.md` and return its path."""
    path = app / "docs" / "micro" / where / slug / "PLAN.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    described = f"description: {description}\n" if description else ""
    section = "" if card is None else f"## Outcome\n{outcome(card)}\n"
    path.write_text(
        f"---\ntask: {task}\n{described}status: {status}\n---\n\n"
        f"## Surgical Scope\n{scope}\n\n{section}## Execution Log\n",
        encoding="utf-8",
    )
    return path


def digest(app, month, cards) -> pathlib.Path:
    """Write `docs/micro/archive/<month>.md`; `cards` is a list of (slug, card)."""
    path = app / "docs" / "micro" / "archive" / f"{month}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    sections = "".join(f"## {slug}\n{outcome(card)}\n" for slug, card in cards)
    path.write_text(f"# {month}\n\nFull plans are in git history.\n\n{sections}", encoding="utf-8")
    return path


def run(cwd, *args) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=cwd, capture_output=True,
                          text=True, env=env, check=False)


def case_recall_by_file_ranks_and_caps():
    A, B, C = "20260901-exact-file", "20260902-folder", "20260903-other-folder"
    D, E = "20260904-grader", "20260905-docs"
    with world() as app:
        for slug, name, watch in ((A, "src/report.py", "w" * 300), (B, "src/", "nothing"),
                                  (C, "other/report.py", "nothing"),
                                  (D, "claude/skill-sources/micro-dev-tests/grade.sh", "nothing"),
                                  (E, "docs/x.md", "nothing")):
            plan(app, "", slug, card=((name,), "the report is rounded", "a gap", watch))
        out = run(app, "recall", "src/report.py").stdout
        assert out.splitlines()[0].startswith(A) and B in out
        assert all(s not in out for s in (C, D, E))
        assert all(len(l) <= 200 + len("  watch: ") for l in out.splitlines())
        out = run(app, "recall", "report").stdout
        assert out.count("[done]") == 3 and out.splitlines()[-1] == "2 more match: narrow the terms"
        out = run(app, "recall", "report.py").stdout
        assert A in out and C in out                                  # bare file name
        assert A in run(app, "recall", "./src/").stdout               # folder, normalised
        assert run(app, "recall", "claude/skill-sources/micro-dev").stdout.strip() == "no past plan matches"


def case_recall_reads_three_stores_and_plans_without_card():
    P1, P2, P3 = "20260901-active-old", "20260902-archived", "20260903-digest-only"
    P4, P5 = "20260904-empty-labels", "20260905-two-line-field"
    card = (("x/y.py",), "from the folder", "a reason", "nothing")
    scope = "- **Files touched**: `lib/a.py`, `lib/b.py` — run `make check` after\n- **Files NOT touched**: `lib/c.py`"
    with world() as app:
        plan(app, "", P1, status="planned", description="zebra", scope=scope)
        plan(app, f"archive/{month(-3)}", P2, card=card)
        digest(app, month(-3), [(P2, (("x/y.py",), "stale", "a reason", "nothing")),
                                (P3, (("z.py",), "pelican", "a reason", "nothing"))])
        plan(app, "", P4, card=((), "", "", ""))
        plan(app, "", P5, card=(("m.py",), "one", "first part\n  second part", "nothing"))
        for slug, word in ((P1, "zebra"), (P2, "folder"), (P3, "pelican")):
            assert slug in run(app, "recall", word).stdout
        out = run(app, "recall", "lib/a.py").stdout
        assert P1 in out and "  task: " in out and "`make check`" not in out
        assert P1 not in run(app, "recall", "lib/c.py").stdout
        out = run(app, "recall", P2).stdout
        assert out.count(P2 + " [") == 1 and "from the folder" in out and "stale" not in out
        for slug in (P4, P5):
            out = run(app, "recall", slug).stdout
            assert "  task: " in out and "changed:" not in out
        folder_without_docs_micro = app.parent
        assert run(folder_without_docs_micro, "recall", "x").returncode == 2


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
    print(f"PASS: test-micro ({len(cases)} cases)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

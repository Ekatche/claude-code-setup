#!/usr/bin/env python3
"""micro.py: recall of past micro-dev plans, and compaction of past months.

Each case builds a throwaway git repository with the project under `app/` and
runs the real command line. Stdlib and git only, no network, no service.
"""
import contextlib
import datetime
import importlib.util
import os
import pathlib
import shlex
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "claude" / "skill-sources" / "micro-dev" / "scripts" / "micro.py"
# The machine's own git settings (ignore file, hooks, signing) must not reach the throwaway repositories.
os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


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


def git(*args, cwd) -> str:
    return subprocess.run(["git", *map(str, args)], cwd=cwd, check=True, capture_output=True, text=True).stdout


def commit_all(app) -> None:
    git("add", "-A", cwd=app)
    git("commit", "-q", "-m", "work", cwd=app)


def tree(folder) -> dict[str, bytes]:
    """Every file under `folder` with its content."""
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def load_module():
    spec = importlib.util.spec_from_file_location("micro", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPT.parent))  # micro.py imports its sibling micro_cards.py
    sys.dont_write_bytecode = True
    spec.loader.exec_module(module)
    return module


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


def next_line(out: str) -> str:
    """The one command printed after `next: `."""
    [command] = [line.removeprefix("next: ") for line in out.splitlines() if line.startswith("next: ")]
    return command


def recover(text, *, slug, cwd, file="PLAN.md") -> str:
    """Run the two recovery lines of a digest for one file of one plan."""
    log, show = [shlex.split(line.replace("<slug>/PLAN.md", f"{slug}/{file}"))
                 for line in text.splitlines() if line.startswith("git ")]
    commit = git(*log[1:], cwd=cwd).strip()
    revision = " ".join(show[2:]).replace("<that commit>", commit)
    return git("show", revision, cwd=cwd)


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
    P6, P7 = "20260906-nested-scope", "20260907-bare-paths"
    card = (("x/y.py",), "from the folder", "a reason", "nothing")
    scope = "- **Files touched**: `lib/a.py`, `lib/b.py` — run `make check` after\n- **Files NOT touched**: `lib/c.py`"
    nested = ("- **Files touched**:\n  - `nest/a.py`\n  - `nest/b.py` — new\n"
              "  - `nest/c.py`, `nest/d.py` — keeps `half_up`, then `make lint`\n- **Files NOT touched**: `nest/e.py`")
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
        plan(app, "", P6, scope=nested)
        for name in "abcd":
            out = run(app, "recall", f"nest/{name}.py").stdout
            assert P6 in out and "`half_up`" not in out and "`make lint`" not in out
        assert P6 not in run(app, "recall", "nest/e.py").stdout
        path = plan(app, "", P7, card=(("bare/one.py", "bare/two.py"), "a change", "a reason", "nothing"))
        path.write_text(path.read_text(encoding="utf-8").replace("`", ""), encoding="utf-8")
        out = run(app, "recall", "bare/two.py").stdout
        assert "  files: `bare/one.py`, `bare/two.py`" in out and "  changed: a change" in out
        path.write_text(path.read_text(encoding="utf-8").replace("bare/one.py,", "`bare/one.py`, ,"), encoding="utf-8")
        for name in ("bare/one.py", "bare/two.py"):                   # backticks on one name only
            assert "  files: `bare/one.py`, `bare/two.py`\n" in run(app, "recall", name).stdout
        text = path.read_text(encoding="utf-8")
        for value in ("`bare/one.py` (new), bare/two.py", "`bare/one.py` and `bare/two.py`"):
            path.write_text(text.replace("`bare/one.py`, , bare/two.py", value), encoding="utf-8")
            out = run(app, "recall", "bare/one.py").stdout
            assert "  files: `bare/one.py`, `bare/two.py`\n" in out, value
        card = (("mix/a.py", "mix/b.py"), "a change", "a reason", "nothing")
        mixed = digest(app, month(-4), [("20260601-mixed", card)])
        mixed.write_text(mixed.read_text(encoding="utf-8").replace("`mix/b.py`", "mix/b.py"), encoding="utf-8")
        assert "  files: `mix/a.py`, `mix/b.py`\n" in run(app, "recall", "mix/b.py").stdout
        folder_without_docs_micro = app.parent
        assert run(folder_without_docs_micro, "recall", "x").returncode == 2


def case_compact_writes_the_digest_and_is_repeatable():
    old = month(-3)
    A, B, C, U, LATE = "20260905-a", "20260906-b", "20260907-c", "20260908-untracked", "20260909-late"
    with world() as app, tempfile.TemporaryDirectory() as elsewhere:
        repo, archive = app.parent, app / "docs" / "micro" / "archive"
        (app / ".gitignore").write_text(".DS_Store\n", encoding="utf-8")
        noted = plan(app, f"archive/{old}", A, card=(("api/format.py",), "rounds half-up", "gaps of 0.01", "Decimal only"))
        noted.write_text(noted.read_text(encoding="utf-8").replace("py`\n", "py` (new)\n"), encoding="utf-8")
        plan(app, f"archive/{old}", B, task="Fix b", scope="- **Files touched**: `src/b.py`")
        folder = plan(app, f"archive/{old}", C, card=(("c.py", "c2.py"), "c changed", "c why", "c watch")).parent
        mixed = (folder / "PLAN.md").read_text(encoding="utf-8").replace("`c2.py`", "c2.py")
        (folder / "PLAN.md").write_text(mixed, encoding="utf-8")
        (folder / "stale.py").write_text("stale\n", encoding="utf-8")
        (folder / ".DS_Store").write_text("x", encoding="utf-8")
        log = archive / old / f"DAILY_LOG-{old}-12.md"
        log.write_text(f"# {old}-12\n\n- [x] 09:42 fix-typo — Fix the install command\n", encoding="utf-8")
        # A hostile repository plants a link where a draft with a fixed name would be written.
        outside = pathlib.Path(elsewhere) / "outside.txt"
        outside.write_text("untouched\n", encoding="utf-8")
        (archive / f".{old}.md.tmp").symlink_to(outside)
        commit_all(app)
        plan(app, f"archive/{old}", U)

        before = tree(app)
        out = run(app, "compact").stdout
        assert tree(app) == before
        assert out.strip().endswith("ready: 4")
        assert f"compact {old}/{C}, deletes ignored .DS_Store\n" in out and out.count("deletes ignored") == 1
        out = run(app, "compact", "--apply").stdout
        assert f"wrote docs/micro/archive/{old}.md\n" in out
        assert outside.read_text(encoding="utf-8") == "untouched\n" and not (archive / f"{old}.md").is_symlink()
        assert {path.name for path in archive.iterdir()} == {old, f"{old}.md", f".{old}.md.tmp"}
        d = (archive / f"{old}.md").read_text(encoding="utf-8")
        mask = os.umask(0)
        os.umask(mask)
        assert (archive / f"{old}.md").stat().st_mode & 0o777 == 0o666 & ~mask   # a new digest follows the umask
        assert outcome((("api/format.py",), "rounds half-up", "gaps of 0.01", "Decimal only")) in d
        assert outcome((("c.py", "c2.py"), "c changed", "c why", "c watch")) in d
        assert "- task: Fix b" in d and "- files: `src/b.py`" in d
        assert d.count("## Fast path") == 1
        assert f"- {old}-12 [x] 09:42 fix-typo — Fix the install command\n" in d and f"# {old}-12" not in d
        assert not any((archive / old / slug).exists() for slug in (A, B, C)) and not log.exists()
        assert (archive / old / U).exists()

        # Undo, then apply again: nothing is duplicated.
        git("restore", "--", f"docs/micro/archive/{old}", cwd=app)
        assert (archive / old / A / "PLAN.md").exists()
        run(app, "compact", "--apply")
        assert (archive / f"{old}.md").read_text(encoding="utf-8") == d
        assert all(d.count(f"## {s}\n") == 1 for s in (A, B, C)) and d.count(f"- {old}-12 ") == 1

        # The printed command stages the digest and the deletions, and leaves U alone.
        subprocess.run(next_line(out), shell=True, cwd=app, check=True, capture_output=True)
        status = git("status", "--porcelain", "-uall", cwd=app).splitlines()
        assert [line for line in status if U in line] == [f"?? app/docs/micro/archive/{old}/{U}/PLAN.md"]
        assert all(line[1] == " " for line in status if U not in line)
        git("commit", "-q", "-m", "compact", cwd=app)
        for cwd in (app, repo):
            assert "## Outcome" in recover(d, slug=A, cwd=cwd)
            assert recover(d, slug=C, file="stale.py", cwd=cwd) == "stale\n"
        assert A in run(app, "recall", "api/format.py").stdout
        out = run(app, "recall", "src/b.py").stdout
        assert f"{B} [done] docs/micro/archive/{old}.md\n" in out and "  task: Fix b" in out

        # Nothing left to compact: the digest stays. A plan closed late joins it, and the empty folder goes.
        assert run(app, "compact", "--apply").stdout.strip().endswith("ready: 0")
        assert (archive / f"{old}.md").read_text(encoding="utf-8") == d
        (archive / old / U).rename(archive / old / LATE)
        commit_all(app)
        (archive / f"{old}.md").chmod(0o600)
        run(app, "compact", "--apply")
        assert (archive / f"{old}.md").stat().st_mode & 0o777 == 0o600   # a rebuilt digest keeps its mode
        d = (archive / f"{old}.md").read_text(encoding="utf-8")
        assert all(d.count(f"## {s}\n") == 1 for s in (A, B, C, LATE)) and d.count(f"- {old}-12 ") == 1
        assert "- task: Fix b" in d and not (archive / old).exists()


def case_compact_keeps_what_the_default_branch_does_not_hold():
    old, date = month(-3), datetime.date
    U, M, S, W = "20260901-untracked", "20260902-moved", "20260903-side", "20260904-edited"
    P, R, I, N = "20260905-planned", "20260906-recent", "20260907-ignored", "20260908-extra-file"
    card = (("x.py",), "a change", "a reason", "nothing")
    with world() as app:
        archive = app / "docs" / "micro" / "archive"
        (app / ".gitignore").write_text(f"{I}/\n", encoding="utf-8")
        plan(app, "", M, card=card)
        edited = plan(app, f"archive/{old}", W, card=card)
        plan(app, f"archive/{old}", P, status="planned")
        extra = plan(app, f"archive/{old}", N, card=card).with_name("notes.md")
        plan(app, f"archive/{month(-1)}", R, card=card)
        commit_all(app)
        git("checkout", "-q", "-b", "side", cwd=app)
        plan(app, f"archive/{old}", S, card=card)
        commit_all(app)
        git("checkout", "-q", "main", cwd=app)
        for slug in (U, S, I):
            plan(app, f"archive/{old}", slug, card=card)
        git("mv", f"docs/micro/{M}", f"docs/micro/archive/{old}/{M}", cwd=app)
        edited.write_text(edited.read_text(encoding="utf-8") + "one more line\n", encoding="utf-8")
        extra.write_text("not committed\n", encoding="utf-8")

        before = tree(app)
        out = run(app, "compact", "--apply").stdout
        for slug in (U, M, S, W, I, N):
            assert f"{slug}: not in the default branch" in out, slug
        assert f"{P}: status is planned" in out and R not in out
        assert out.strip().endswith("ready: 0") and tree(app) == before and not (archive / f"{old}.md").exists()

        # The remote head wins over the local branch, which may hold commits not pushed yet.
        git("update-ref", "refs/remotes/origin/main", "main", cwd=app)
        git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main", cwd=app)
        extra.unlink()
        assert f"compact {old}/{N}\n" in run(app, "compact").stdout
        extra.write_text("committed, not pushed\n", encoding="utf-8")
        git("add", "--", extra, cwd=app)
        git("commit", "-q", "-m", "local", "--", extra, cwd=app)
        assert f"{N}: not in the default branch" in run(app, "compact").stdout
    # Tags named like the default branch still hold the plan, the branch itself no longer does.
    with world() as app:
        path = plan(app, f"archive/{old}", U, card=card)
        commit_all(app)
        for name in ("main", "origin/main"):
            git("tag", name, cwd=app)
        git("rm", "-q", "--cached", "--", path, cwd=app)
        git("commit", "-q", "-m", "drop the plan", cwd=app)
        assert f"{U}: not in the default branch" in run(app, "compact").stdout
        git("update-ref", "refs/remotes/origin/main", "refs/heads/main", cwd=app)
        git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main", cwd=app)
        assert f"{U}: not in the default branch" in run(app, "compact", "--apply").stdout and path.exists()
    # Git cannot hash a broken link or a link to a folder: each one blocks its own plan, not the month.
    with world() as app:
        broken, linked, *_ = [plan(app, f"archive/{old}", slug, card=card).parent for slug in (U, W, N, S)]
        commit_all(app)
        (broken / "gone.txt").symlink_to("missing")
        (linked / "folder").symlink_to(app)
        out = run(app, "compact").stdout
        assert all(f"{slug}: not in the default branch" in out for slug in (U, W))
        assert all(f"compact {old}/{slug}\n" in out for slug in (N, S)) and out.endswith("ready: 2\n")
    with world() as app:
        for slug in (U, W):
            plan(app, f"archive/{old}", slug, card=card)
        commit_all(app)
        git("branch", "-m", "trunk", cwd=app)
        *lines, last = run(app, "compact", "--apply").stdout.splitlines()
        assert len(lines) == 2 and all(line.endswith(": no default branch found") for line in lines)
        assert last == "ready: 0"
    with tempfile.TemporaryDirectory() as tmp:
        (pathlib.Path(tmp) / "docs" / "micro").mkdir(parents=True)
        done = run(tmp, "compact")
        assert done.returncode == 2 and len(done.stderr.splitlines()) == 1 and not done.stdout
    micro = load_module()
    assert micro.is_old("2026-11", date(2027, 1, 15)) and not micro.is_old("2026-12", date(2027, 1, 15))
    assert not micro.is_old("2026-13", date(2027, 6, 1)) and not micro.is_old("notes", date(2027, 6, 1))


def case_compact_blocks_only_the_plan_git_cannot_hash():
    old, card = month(-3), (("x.py",), "a change", "a reason", "nothing")
    A, B, C, D = "20260901-unreadable-file", "20260902-unreadable-plan", "20260903-newline", "20260904-plain"
    with world() as app:
        paths = [plan(app, f"archive/{old}", slug, card=card) for slug in (A, B, C, D)]
        paths[2].with_name("two\nlines.md").write_text("committed\n", encoding="utf-8")
        commit_all(app)
        locked = paths[0].with_name("notes.md")
        locked.write_text("not committed\n", encoding="utf-8")
        locked.chmod(0)
        out = run(app, "compact").stdout
        assert f"keep    {old}/{A}: not in the default branch\n" in out
        assert all(f"compact {old}/{slug}\n" in out for slug in (B, C, D)) and out.endswith("ready: 3\n")
        if os.geteuid():  # root reads every file
            paths[1].chmod(0)
            out = run(app, "compact").stdout
            assert f"keep    {old}/{B}: not in the default branch\n" in out and out.endswith("ready: 2\n")


def case_compact_keeps_an_ignored_link_to_a_plan():
    old, card = month(-3), (("x.py",), "a change", "a reason", "nothing")
    A, B, LINK = "20260901-first", "20260902-second", "20260900-link"
    with world() as app, tempfile.TemporaryDirectory() as tmp:
        outside = pathlib.Path(tmp)
        plan(outside, "", LINK, card=card)
        before = tree(outside)
        (app / ".gitignore").write_text(f"{LINK}\n", encoding="utf-8")
        for slug in (A, B):
            plan(app, f"archive/{old}", slug, card=card)
        commit_all(app)
        archive = app / "docs" / "micro" / "archive"
        link = archive / old / LINK
        link.symlink_to(outside / "docs" / "micro" / LINK)
        done = run(app, "compact", "--apply")
        assert done.returncode == 0, done.stderr
        assert f"keep    {old}/{LINK}: not in the default branch\n" in done.stdout and done.stdout.endswith("ready: 2\n")
        assert link.is_symlink() and tree(outside) == before
        assert [path.name for path in (archive / old).iterdir()] == [LINK]
        assert LINK not in (archive / f"{old}.md").read_text(encoding="utf-8")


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

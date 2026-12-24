#!/usr/bin/env python3
"""micro.py: recall of past micro-dev plans, and compaction of past months.

Each case builds a throwaway git repository with the project under `app/` and
runs the real command line. Stdlib and git only, no network, no service.
"""
import datetime
import os
import pathlib
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True  # no __pycache__ next to the tests

from micro_world import (A, B, C, LATE, U, commit_all, compact, digest, git, hits, load_module, locked_folder,
                         month, next_line, old_month, outcome, plan, recover, run, run_cases, tree, world)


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
        assert all(len(l) <= 200 + len("  watch:  [cut]") for l in out.splitlines())
        assert "  watch: " + "w" * 200 + " [cut]\n" in out and "  changed: the report is rounded\n" in out
        (app.parent / "alias").symlink_to(app)
        for same_file in (app / "src/report.py", app.parent / "alias/src/report.py"):
            assert run(app, "recall", same_file).stdout == out        # an absolute path, read from the project root
        assert not hits(run(app, "recall", app.parent / "src/report.py", "", " ").stdout)
        out = run(app, "recall", "report").stdout
        assert out.count("[done]") == 3 and out.splitlines()[-1] == "2 more match: narrow the terms"
        out = run(app, "recall", "report.py").stdout
        assert A in out and C in out                                  # bare file name
        assert A in run(app, "recall", "./src/").stdout               # folder, normalised
        assert run(app, "recall", "claude/skill-sources/micro-dev").stdout.strip() == "no past plan matches"


def case_recall_orders_by_file_then_words_then_newest():
    FOLDER, BOTH, ONE, NEWEST = "20260901-folder-hit", "20260902-both-words", "20260904-one-word", "20260905-word-only"
    with world() as app:
        for slug, name, changed in ((FOLDER, "src/", "nothing here"), (BOTH, "a.py", "totals and decimals"),
                                    (ONE, "b.py", "totals"), (NEWEST, "c.py", "the report totals")):
            plan(app, "", slug, card=((name,), changed, "a reason", "nothing"))
        done = run(app, "recall", "src/report.py", "report")
        assert done.returncode == 0 and hits(done.stdout) == [FOLDER, NEWEST]   # a file hit before a word, however old
        assert hits(run(app, "recall", "totals", "decimals").stdout) == [BOTH, NEWEST, ONE]
        done = run(app, "recall", "zebra")
        assert done.returncode == 0 and done.stdout == "no past plan matches\n"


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
        (app / "docs/micro/20260906-folder-plan/PLAN.md").mkdir(parents=True)   # two stores that cannot be read
        (app / "docs/micro/archive" / f"{month(-5)}.md").symlink_to("missing")
        done = run(app, "recall", "zebra")
        assert done.returncode == 0 and hits(done.stdout) == [P1] and done.stderr.count(": skipped ") == 2
        folder_without_docs_micro = app.parent
        assert run(folder_without_docs_micro, "recall", "x").returncode == 2


def case_recall_reads_a_nested_file_list():
    P6 = "20260906-nested-scope"
    nested = ("- **Files touched**:\n  - `nest/a.py`\n  - `nest/b.py` — new\n"
              "  - `nest/c.py`, `nest/d.py` — keeps `half_up`, then `make lint`\n- **Files NOT touched**: `nest/e.py`")
    with world() as app:
        plan(app, "", P6, scope=nested)
        for name in "abcd":
            out = run(app, "recall", f"nest/{name}.py").stdout
            assert P6 in out and "`half_up`" not in out and "`make lint`" not in out
        assert P6 not in run(app, "recall", "nest/e.py").stdout


def case_recall_reads_paths_with_or_without_backticks():
    P7 = "20260907-bare-paths"
    with world() as app:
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


def case_compact_writes_the_digest():
    with old_month() as (app, archive, old, outside):
        log = archive / old / f"DAILY_LOG-{old}-12.md"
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
        assert d.count("## Fast path") == 1 and "hand edits are lost" in d.split("## ")[0]
        assert f"- {old}-12 [x] 09:42 fix-typo — Fix the install command\n" in d and f"# {old}-12" not in d
        assert not any((archive / old / slug).exists() for slug in (A, B, C)) and not log.exists()
        assert (archive / old / U).exists()


def case_compact_applied_twice_duplicates_nothing():
    with old_month() as (app, archive, old, _):
        _, d = compact(app, archive, old)

        # Undo, then apply again: nothing is duplicated.
        git("restore", "--", f"docs/micro/archive/{old}", cwd=app)
        assert (archive / old / A / "PLAN.md").exists()
        run(app, "compact", "--apply")
        assert (archive / f"{old}.md").read_text(encoding="utf-8") == d
        assert all(d.count(f"## {s}\n") == 1 for s in (A, B, C)) and d.count(f"- {old}-12 ") == 1


def case_compact_prints_the_command_that_stages_it():
    with old_month() as (app, archive, old, _):
        repo = app.parent
        out, d = compact(app, archive, old)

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


def case_compact_adds_a_late_plan_to_the_digest():
    with old_month() as (app, archive, old, _):
        out, d = compact(app, archive, old)
        subprocess.run(next_line(out), shell=True, cwd=app, check=True, capture_output=True)
        git("commit", "-q", "-m", "compact", cwd=app)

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
    old = month(-3)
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
        assert f"{S}: not in the default branch" in run(app, "compact").stdout   # committed, on the side branch only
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


def case_compact_is_not_fooled_by_a_tag():
    old, U = month(-3), "20260901-untracked"
    card = (("x.py",), "a change", "a reason", "nothing")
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


def case_compact_blocks_each_link_git_cannot_hash():
    old, card = month(-3), (("x.py",), "a change", "a reason", "nothing")
    U, W, N, S = "20260901-untracked", "20260904-edited", "20260908-extra-file", "20260903-side"
    # Git cannot hash a broken link or a link to a folder: each one blocks its own plan, not the month.
    with world() as app:
        broken, linked, *_ = [plan(app, f"archive/{old}", slug, card=card).parent for slug in (U, W, N, S)]
        commit_all(app)
        (broken / "gone.txt").symlink_to("missing")
        (linked / "folder").symlink_to(app)
        out = run(app, "compact").stdout
        assert all(f"{slug}: not in the default branch" in out for slug in (U, W))
        assert all(f"compact {old}/{slug}\n" in out for slug in (N, S)) and out.endswith("ready: 2\n")


def case_compact_needs_a_default_branch():
    old, card = month(-3), (("x.py",), "a change", "a reason", "nothing")
    U, W = "20260901-untracked", "20260904-edited"
    with world() as app:
        for slug in (U, W):
            plan(app, f"archive/{old}", slug, card=card)
        commit_all(app)
        git("branch", "-m", "trunk", cwd=app)
        *lines, last = run(app, "compact", "--apply").stdout.splitlines()
        assert len(lines) == 2 and all(line.endswith(": no default branch found") for line in lines)
        assert last == "ready: 0"


def case_compact_needs_a_git_repository():
    with tempfile.TemporaryDirectory() as tmp:
        (pathlib.Path(tmp) / "docs" / "micro").mkdir(parents=True)
        done = run(tmp, "compact")
        assert done.returncode == 2 and len(done.stderr.splitlines()) == 1 and not done.stdout


def case_month_is_old_across_a_year_change():
    date = datetime.date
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
        with locked_folder(paths[3]):
            out = run(app, "compact", "--apply").stdout
            assert f"keep    {old}/{D}: not in the default branch\n" in out and paths[3].exists()


def case_compact_keeps_an_ignored_link_to_a_plan():
    old, card = month(-3), (("x.py",), "a change", "a reason", "nothing")
    A, B, LINK = "20260901-first", "20260902-second", "20260900-link"
    with world() as app, tempfile.TemporaryDirectory() as tmp:
        outside = pathlib.Path(tmp)
        plan(outside, "", LINK, card=card)
        planted = digest(outside, old, [("20260101-outside", card)])
        before = tree(outside)
        (app / ".gitignore").write_text(f"{LINK}\n", encoding="utf-8")
        for slug in (A, B):
            plan(app, f"archive/{old}", slug, card=card)
        commit_all(app)
        archive = app / "docs" / "micro" / "archive"
        link = archive / old / LINK
        link.symlink_to(outside / "docs" / "micro" / LINK)
        (archive / f"{old}.md").symlink_to(planted)                   # a digest that is a link is not read
        done = run(app, "compact", "--apply")
        assert done.returncode == 0, done.stderr
        assert f"keep    {old}/{LINK}: not in the default branch\n" in done.stdout and done.stdout.endswith("ready: 2\n")
        assert link.is_symlink() and tree(outside) == before
        assert [path.name for path in (archive / old).iterdir()] == [LINK]
        text = (archive / f"{old}.md").read_text(encoding="utf-8")
        assert LINK not in text and "20260101-outside" not in text and not (archive / f"{old}.md").is_symlink()


if __name__ == "__main__":
    sys.exit(run_cases(globals(), "test-micro"))

#!/usr/bin/env python3
"""micro-archive-sweep.sh: what the session hook moves, and what it says can be compacted.

Each case runs the real hook on throwaway git repositories. A run that moves
something gets a PATH folder that holds only the tools the hook calls, so it
never starts mgrep. Stdlib and git only, no network, no service.
"""
import os
import pathlib
import sys
import tempfile

sys.dont_write_bytecode = True  # no __pycache__ next to the tests

from micro_world import B, commit_all, fake_config, hook_worlds, plan, run_cases, run_hook, tree

CARD = (("x.py",), "a change", "a reason", "nothing")
MOVED = f"archive/{B[:4]}-{B[4:6]}/{B}/PLAN.md"  # where the hook puts the done plan B


def case_hook_reports_only_what_can_be_compacted():
    with hook_worlds() as (apps, config, home, bare, _):
        before = [tree(app) for app in apps]
        runs = [run_hook(app, config, home) for app in apps] + [run_hook(apps[1], config, home, bare)]
        assert all(done.returncode == 0 and not done.stderr for done in runs), [done.stderr for done in runs]
        untracked, committed, no_repository, no_python = [done.stdout for done in runs]
        assert untracked == "" and no_repository == "" and no_python == ""
        assert len(committed.splitlines()) == 1 and committed.startswith("micro-dev — 1 ")
        assert 'micro.py" compact`' in committed and 'micro.py" compact --apply`' in committed
        assert [tree(app) for app in apps] == before
        assert not list(home.rglob("micro_cards*.pyc"))


def case_hook_is_silent_when_the_listing_cannot_be_trusted():
    silent = (None, "print('junk')", "print('ready: 5')\nprint('junk')", "print('ready: 03')",
              "import sys\nprint('ready: 4')\nsys.exit(3)")
    with hook_worlds() as (apps, _, home, _, _), tempfile.TemporaryDirectory() as tmp:
        for number, body in enumerate(silent):
            done = run_hook(apps[1], fake_config(pathlib.Path(tmp) / str(number), body), home)
            assert done.returncode == 0 and done.stdout == "" and not done.stderr, repr(body)
        # The same fake script with a count as its last line is heard: the runs above did reach it.
        done = run_hook(apps[1], fake_config(pathlib.Path(tmp) / "heard", "print('junk')\nprint('ready: 5')"), home)
        assert done.returncode == 0 and done.stdout.startswith("micro-dev — 5 ")


def case_hook_listing_leaves_the_git_index_alone():
    with hook_worlds() as (apps, config, home, _, _):
        index = apps[1].parent / ".git" / "index"
        tracked = next(apps[1].rglob("PLAN.md"))
        os.utime(tracked, (1, 1))  # git status would write the new time of the file into the index
        before = index.read_bytes()
        assert run_hook(apps[1], config, home).stdout.startswith("micro-dev — 1 ")
        assert index.read_bytes() == before


def case_hook_moves_a_done_plan_to_its_month():
    with hook_worlds() as (apps, config, home, _, tools):
        untracked, committed, _ = apps
        plan(untracked, "", B, card=CARD)
        plan(committed, "", B, card=CARD)
        commit_all(committed)
        for app, more in ((untracked, []), (committed, ["micro-dev — 1 élément(s) compactable(s)"])):
            done = run_hook(app, config, home, tools)
            micro = app / "docs" / "micro"
            assert done.returncode == 0 and not done.stderr, done.stderr
            assert (micro / MOVED).is_file() and not (micro / B).exists()
            first, *rest = done.stdout.splitlines()
            assert first.startswith("micro-dev — balayage d'archive : 1 élément(s) déplacé(s)") and f"({B})" in first
            assert [line.split(" dans ")[0] for line in rest] == more


if __name__ == "__main__":
    sys.exit(run_cases(globals(), "test-micro-hook"))

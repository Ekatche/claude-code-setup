"""Throwaway repositories, plans and digests for tests/test-micro.py and tests/test-micro-hook.py.

Stdlib and git only.
"""
import contextlib
import datetime
import importlib.util
import json
import os
import pathlib
import shlex
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "claude" / "skill-sources" / "micro-dev" / "scripts" / "micro.py"
HOOK = ROOT / "claude" / "hooks" / "micro-archive-sweep.sh"
# Everything the hook may call, without python3 and without mgrep.
NO_PYTHON = ("bash", "git", "jq", "cat", "grep", "head", "date", "mkdir", "mv")
# What a caller exports (a git hook sets GIT_DIR) must not point the tests at a real repository.
for _name in [name for name in os.environ if name.startswith("GIT_")]:
    del os.environ[_name]
# The machine's own git settings (ignore file, hooks, signing) must not reach the throwaway repositories,
# and a temporary folder that sits inside a work tree is still outside any repository.
os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                  GIT_CEILING_DIRECTORIES=os.path.realpath(tempfile.gettempdir()))
# The three closed plans of the old month, the one never committed, and the one closed late.
A, B, C, U, LATE = "20260905-a", "20260906-b", "20260907-c", "20260908-untracked", "20260909-late"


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


def hits(out: str) -> list[str]:
    """Slugs of the cards a recall printed, in the order it printed them."""
    return [line.split()[0] for line in out.splitlines() if line[:1] != " " and " [" in line]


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


def closed_month(app, old, outside) -> None:
    """An old month with three committed plans, their daily log, and one plan never committed."""
    archive = app / "docs" / "micro" / "archive"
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
    outside.write_text("untouched\n", encoding="utf-8")
    (archive / f".{old}.md.tmp").symlink_to(outside)
    commit_all(app)
    plan(app, f"archive/{old}", U)


@contextlib.contextmanager
def old_month():
    """Yield (app, archive, month, outside file) once the old month is ready to compact."""
    old = month(-3)
    with world() as app, tempfile.TemporaryDirectory() as elsewhere:
        outside = pathlib.Path(elsewhere) / "outside.txt"
        closed_month(app, old, outside)
        yield app, app / "docs" / "micro" / "archive", old, outside


def compact(app, archive, old) -> tuple[str, str]:
    """Apply the compaction; return what it printed and the digest it wrote."""
    out = run(app, "compact", "--apply").stdout
    return out, (archive / f"{old}.md").read_text(encoding="utf-8")


@contextlib.contextmanager
def locked_folder(plan_path):
    """Give a plan a sub-folder nobody can list, holding a file that was never committed."""
    folder = plan_path.with_name("locked")
    folder.mkdir()
    (folder / "notes.md").write_text("not committed\n", encoding="utf-8")
    folder.chmod(0)
    try:
        yield
    finally:
        folder.chmod(0o755)  # the throwaway repository must stay removable


def run_cases(scope: dict, name: str) -> int:
    """Run every `case_*` function of `scope`: one line per failure, then the count or one PASS line."""
    cases = [value for key, value in sorted(scope.items()) if key.startswith("case_")]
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
    print(f"PASS: {name} ({len(cases)} cases)")
    return 0


def tool_folder(folder, *, python: bool) -> pathlib.Path:
    """A PATH folder that holds only what the hook calls, with python3 when asked. Never mgrep."""
    folder.mkdir(parents=True)
    for name in NO_PYTHON:
        target = shutil.which(name)
        assert target, f"{name} is needed by the hook cases"
        (folder / name).symlink_to(target)
    if python:
        (folder / "python3").symlink_to(sys.executable)
    return folder


def fake_config(folder, body=None) -> pathlib.Path:
    """A config folder whose `micro.py` is `body`, or that holds no script at all."""
    scripts = folder / "skills" / "micro-dev" / "scripts"
    scripts.mkdir(parents=True)
    if body is not None:
        (scripts / "micro.py").write_text(body, encoding="utf-8")
    return folder


@contextlib.contextmanager
def hook_worlds():
    """Yield (worlds, config folder, HOME, PATH folder without python3, PATH folder with it) for the session hook.

    The old month holds, in turn: only an untracked plan, a committed done plan, a plan outside any repository.
    """
    old, card = month(-3), (("x.py",), "a change", "a reason", "nothing")
    with world() as untracked, world() as committed, tempfile.TemporaryDirectory() as tmp:
        base = pathlib.Path(os.path.realpath(tmp))
        (untracked / ".gitignore").write_text(".DS_Store\n", encoding="utf-8")
        commit_all(untracked)
        plan(untracked, f"archive/{old}", U, card=card)
        plan(committed, f"archive/{old}", A, card=card)
        commit_all(committed)
        plan(base / "app", f"archive/{old}", A, card=card)
        config, home = base / "cfg", base / "home"
        for folder in (config / "skills", home):
            folder.mkdir(parents=True)
        (config / "skills" / "micro-dev").symlink_to(SCRIPT.parent.parent)
        bare, tools = tool_folder(base / "bin", python=False), tool_folder(base / "bin-python", python=True)
        yield (untracked, committed, base / "app"), config, home, bare, tools


def run_hook(app, config, home, path=None) -> subprocess.CompletedProcess:
    """One session start in `app`, with an installed config folder and, optionally, another PATH."""
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(config), "HOME": str(home), "PATH": str(path or os.environ["PATH"])}
    env.pop("PYTHONDONTWRITEBYTECODE", None)  # the script itself must not write a cache of its sibling
    env["PYTHONPYCACHEPREFIX"] = str(home)  # where the case looks for one, whatever the skill folder already holds
    return subprocess.run(["bash", str(HOOK)], cwd=home, input=json.dumps({"cwd": str(app)}),
                          capture_output=True, text=True, env=env, check=False)

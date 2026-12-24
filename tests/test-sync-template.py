#!/usr/bin/env python3
"""The sync project template: scaffold.py, the project it produces and its size budget.

Each case runs the real command line on folders thrown away afterwards. Stdlib
only; the checks inside a scaffolded project need uv (and its package index on a
cold cache) and are skipped with a notice without it.
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILL = ROOT / "claude" / "skill-sources" / "sync-new-project"
TEMPLATE = SKILL / "template"
NAME = "demo-sync"
CACHES = {".venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", "var"}
EXPECTED = {
    ".env.example", ".gitignore", ".gitlab-ci.yml", "Makefile", "README.md", "VERSION",
    "pyproject.toml", "uv.lock", "scheduler.py", "docker/Dockerfile", "docker/compose.yaml",
    "docker/Dockerfile.dockerignore", "flows/to_hubspot/companies.py", "flows/from_hubspot/deals.py",
    "lib/config.py", "lib/csvfile.py", "lib/files.py", "lib/hubspot.py", "lib/hubspot_send.py", "lib/mapping.py",
    "lib/state.py", "mappings/to_hubspot/companies.json", "mappings/from_hubspot/deals.json",
    "tests/test_flows.py", "tests/test_hubspot.py", "tests/test_mapping.py",
}


def files(root: pathlib.Path) -> dict[str, bytes]:
    """Every file under root by relative POSIX path, caches left out."""
    found = {}
    for folder, folders, names in os.walk(root):
        folders[:] = [name for name in folders if name not in CACHES]
        for name in names:
            path = pathlib.Path(folder, name)
            found[path.relative_to(root).as_posix()] = path.read_bytes()
    return found


def run(*command: object, cwd: pathlib.Path = ROOT) -> subprocess.CompletedProcess:
    # What would change how a scaffolded project behaves is left out.
    foreign = ("SYNC_", "HUBSPOT_", "SFTP_", "VIRTUAL_ENV")
    env = {key: value for key, value in os.environ.items() if not key.startswith(foreign)}
    return subprocess.run(
        [str(part) for part in command],
        cwd=cwd, env=env, capture_output=True, text=True, timeout=600, check=False,
    )


def scaffold(
    name: str, dest: pathlib.Path, skill: pathlib.Path = SKILL
) -> subprocess.CompletedProcess:
    return run(sys.executable, skill / "scripts" / "scaffold.py", name, dest)


def output(done: subprocess.CompletedProcess) -> str:
    return f"exit {done.returncode}\n{done.stdout[-3000:]}{done.stderr[-3000:]}"


def made(tmp: str, name: str = NAME) -> pathlib.Path:
    dest = pathlib.Path(tmp, "project")
    done = scaffold(name, dest)
    assert done.returncode == 0, output(done)
    return dest


def case_the_project_holds_the_template_and_nothing_of_the_old_kit():
    with tempfile.TemporaryDirectory() as tmp:
        found = set(files(made(tmp)))
    assert EXPECTED <= found, EXPECTED - found
    old = [p for p in found if p.startswith(("kit/", "contracts/", "src/")) or p == "flows.yaml"]
    assert not old, old


def case_the_name_replaces_the_placeholder():
    with tempfile.TemporaryDirectory() as tmp:
        project = files(made(tmp))
    left = [path for path, content in project.items() if re.search(rb"client[-_]sync", content)]
    assert not left, left
    assert f'name = "{NAME}"'.encode() in project["pyproject.toml"]
    assert f"name: {NAME}".encode() in project["docker/compose.yaml"]


def case_a_bad_name_or_destination_writes_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        dest = pathlib.Path(tmp, "project")
        for name in ("a", "Demo", "demo_sync", "1demo", "demo--sync", "x" * 42, "httpx"):
            done = scaffold(name, dest)
            assert done.returncode == 2 and not dest.exists(), (name, output(done))
        dest.mkdir()
        (dest / "kept.txt").write_text("kept")
        done = scaffold(NAME, dest)
        assert done.returncode == 2 and list(files(dest)) == ["kept.txt"], output(done)


def case_no_environment_file_is_copied():
    # On a copy of the skill folder: the real template must never receive a secret file.
    with tempfile.TemporaryDirectory() as tmp:
        skill = pathlib.Path(tmp, "skill")
        shutil.copytree(SKILL, skill, ignore=shutil.ignore_patterns(*CACHES))
        for path in (".env", ".env.local", ".envrc", "docker/.env", "var/cursor.json"):
            (skill / "template" / path).parent.mkdir(exist_ok=True)
            (skill / "template" / path).write_text("SECRET=1")
        dest = pathlib.Path(tmp, "project")
        done = scaffold(NAME, dest, skill)
        assert done.returncode == 0, output(done)
        copied = [p for p in files(dest) if pathlib.Path(p).name.startswith(".env")]
        assert copied == [".env.example"], copied
        assert not (dest / "var").exists()


def case_the_template_stays_within_its_size_budget():
    lines = {
        path: content.count(b"\n")
        for path, content in files(TEMPLATE).items()
        if path.endswith(".py")
    }
    code = {path: count for path, count in lines.items() if not path.startswith("tests/")}
    tests = {path: count for path, count in lines.items() if path.startswith("tests/")}
    assert sum(code.values()) <= 1150, (sum(code.values()), code)
    assert not {path: count for path, count in code.items() if count > 200}, code
    assert sum(tests.values()) <= 350, (sum(tests.values()), tests)


def case_the_scaffolded_project_passes_its_checks():
    if not shutil.which("uv"):
        print("NOTICE: uv is absent, the scaffolded project is not checked")
        return
    with tempfile.TemporaryDirectory() as tmp:
        # A name sorting after every dependency: the renamed lock file must still be accepted.
        project = made(tmp, "zz-sync")
        for command in (
            ("uv", "lock", "--check"),
            ("uv", "run", "--locked", "pytest", "-q"),
            ("uv", "run", "--locked", "ruff", "check", "."),
        ):
            done = run(*command, cwd=project)
            assert done.returncode == 0, (command, output(done))


def main() -> int:
    cases = [value for name, value in sorted(globals().items()) if name.startswith("case_")]
    failed = 0
    for case in cases:
        try:
            case()
        except Exception as err:  # noqa: BLE001 - every failure is reported, none is swallowed
            failed += 1
            print(f"FAIL: {case.__name__}: {type(err).__name__}: {str(err)[:3000]}")
    if failed:
        print(f"{failed} of {len(cases)} cases failed")
        return 1
    print(f"PASS: test-sync-template ({len(cases)} cases)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

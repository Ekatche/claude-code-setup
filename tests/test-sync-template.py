#!/usr/bin/env python3
"""The sync project template: scaffold.py, kit_diff.py and the project they produce.

Each case runs the real command lines on projects scaffolded into throwaway
folders. Stdlib only; the checks inside a scaffolded project need uv (and its
package index on a cold cache), the compose check needs the Docker CLI. Both
are skipped with a notice when absent.
"""
import functools
import hashlib
import json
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
SCAFFOLD = SKILL / "scripts" / "scaffold.py"
KIT_DIFF = SKILL / "scripts" / "kit_diff.py"
NAME = "demo-sync"
CACHES = {".venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", "var"}
TOKEN = re.compile(rb"client[-_]sync")
JOBS = {
    "lint": "uv run ruff check .",
    "typecheck": "uv run mypy",
    "test": "uv run pytest",
    "validate": "uv run python -m kit validate",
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


def clean_env() -> dict[str, str]:
    """The environment without what would change how a scaffolded project behaves."""
    foreign = ("SYNC_", "HUBSPOT_", "COMPOSE_", "ACME_", "DATABASE_URL", "VIRTUAL_ENV")
    return {key: value for key, value in os.environ.items() if not key.startswith(foreign)}


def run(*command: object, cwd: pathlib.Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(part) for part in command],
        cwd=cwd, env=clean_env(), capture_output=True, text=True, timeout=600, check=False,
    )


def scaffold(dest: pathlib.Path, name: str = NAME) -> subprocess.CompletedProcess:
    return run(sys.executable, SCAFFOLD, dest, "--name", name)


def kit_diff(project: pathlib.Path) -> subprocess.CompletedProcess:
    return run(sys.executable, KIT_DIFF, project)


def output(done: subprocess.CompletedProcess) -> str:
    return f"exit {done.returncode}\n{done.stdout[-3000:]}{done.stderr[-3000:]}"


@functools.cache
def workspace() -> tempfile.TemporaryDirectory:
    return tempfile.TemporaryDirectory()


@functools.cache
def project() -> pathlib.Path:
    """One scaffolded project, shared by the cases that do not modify its sources."""
    dest = pathlib.Path(workspace().name, "shared")
    done = scaffold(dest)
    assert done.returncode == 0, output(done)
    version = (TEMPLATE / "kit" / "KIT_VERSION").read_text().strip()
    assert done.stdout == f"created {dest} (kit {version})\n", output(done)
    return dest


def case_scaffold_renames_everywhere_but_the_kit():
    # A scaffold of its own: the shared one gains caches once its checks have run.
    with tempfile.TemporaryDirectory() as tmp:
        made = pathlib.Path(tmp, "project")
        done = scaffold(made)
        assert done.returncode == 0, output(done)
        check_renamed_copy(made)


def check_renamed_copy(made: pathlib.Path) -> None:
    assert (made / "src" / "demo_sync" / "__init__.py").is_file()
    left = [
        path for path, content in files(made).items()
        if not path.startswith("kit/") and (TOKEN.search(content) or TOKEN.search(path.encode()))
    ]
    assert not left, left
    for compose, name in (("compose.yaml", NAME), ("compose.dev.yaml", f"{NAME}-dev")):
        lines = (made / "docker" / compose).read_text().splitlines()
        assert f"name: {name}" in lines, (compose, name)
    copied = files(made / "kit")
    del copied["MANIFEST.json"]
    assert copied == files(TEMPLATE / "kit")
    skipped = [path.name for path in made.rglob("*") if path.name in CACHES | {".env"}]
    assert not skipped, skipped


def case_manifest_lists_every_kit_file_with_its_hash():
    made = project()
    manifest = json.loads((made / "kit" / "MANIFEST.json").read_text())
    expected = {
        path: hashlib.sha256(content).hexdigest()
        for path, content in files(TEMPLATE / "kit").items()
    }
    assert manifest["kit_version"] == "0.1.0", manifest["kit_version"]
    assert manifest["files"] == expected
    assert list(manifest["files"]) == sorted(expected)


def case_kit_diff_names_what_changed_on_either_side():
    with tempfile.TemporaryDirectory() as tmp:
        made = pathlib.Path(tmp, "project")
        assert scaffold(made).returncode == 0
        done = kit_diff(made)
        assert done.returncode == 0, output(done)
        with (made / "kit" / "errors.py").open("a") as handle:
            handle.write("# local change\n")
        (made / "kit" / "cli.py").unlink()
        (made / "kit" / "local_only.py").write_text("")
        # A manifest that records another hash stands for a template changed since the scaffold.
        manifest_path = made / "kit" / "MANIFEST.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["files"]["settings.py"] = "0" * 64
        manifest_path.write_text(json.dumps(manifest))
        before = files(made)
        done = kit_diff(made)
        assert done.returncode == 1, output(done)
        sections = [block.splitlines()[1:] for block in done.stdout.strip().split("\n\n")]
        assert sections == [
            ["  errors.py", "  settings.py"],
            ["  settings.py"],
            ["  cli.py (template only)", "  local_only.py (project only)"],
        ], output(done)
        assert files(made) == before
        manifest_path.write_text("{")
        assert kit_diff(made).returncode == 2
        manifest_path.unlink()
        assert kit_diff(made).returncode == 2


def case_refused_destination_or_name_writes_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        base = pathlib.Path(tmp)
        (base / "full").mkdir()
        (base / "full" / "keep.txt").write_text("keep")
        (base / "link").symlink_to(base / "full", target_is_directory=True)
        (base / "dangling").symlink_to(base / "nowhere")
        before = sorted(path.name for path in base.rglob("*"))
        refused = [(base / dest, NAME) for dest in ("full", "link", "dangling", "full/keep.txt")]
        bad_names = ("Demo", "a", "1abc", "demo_sync", "../demo", "demo\n", "a" * 42)
        refused += [(base / "new", name) for name in bad_names]
        refused.append((TEMPLATE / "inside-the-template", NAME))
        for dest, name in refused:
            done = scaffold(dest, name)
            assert done.returncode == 2, (dest.name, name, output(done))
        assert sorted(path.name for path in base.rglob("*")) == before
        assert (base / "full" / "keep.txt").read_text() == "keep"
        assert not (TEMPLATE / "inside-the-template").exists()
        (base / "empty").mkdir()
        assert scaffold(base / "empty").returncode == 0


def case_names_that_break_a_project_are_refused():
    broken = ("ab-", "a--b", "kit", "tests", "docker", "contracts", "mappings", "src", "a" * 42)
    broken += ("async", "as", "json", "test", "httpx", "yaml")
    with tempfile.TemporaryDirectory() as tmp:
        base = pathlib.Path(tmp)
        for name in broken:
            done = scaffold(base / "new", name)
            assert done.returncode == 2, (name, output(done))
            assert len(done.stderr.splitlines()) == 1, (name, output(done))
        assert list(base.iterdir()) == []
        for name in ("two-parts", "ab", "a" * 41):
            done = scaffold(base / name, name)
            assert done.returncode == 0, (name, output(done))


def case_imports_stay_sorted_whatever_the_name():
    if not shutil.which("uv"):
        print("NOTICE: uv is absent, the lint of renamed projects is skipped")
        return
    with tempfile.TemporaryDirectory() as tmp:
        # Names on both sides of `kit`, the longest one included: import lines grow with it.
        for name in ("zz-last", "z" * 41):
            made = pathlib.Path(tmp, name)
            assert scaffold(made, name).returncode == 0
            # The ruff of the shared project (same lock), the configuration of the one checked:
            # the verdict of its own `uv run ruff check .`, without one environment per name.
            done = run("uv", "run", "--project", project(), "ruff", "check", ".", cwd=made)
            assert done.returncode == 0, (name, output(done))


def case_template_files_stay_short():
    too_long = []
    for path, content in files(TEMPLATE).items():
        # uv.lock is generated by uv; the limits are for hand-written files.
        limit = 300 if path.startswith(("kit/", "src/")) else 500
        lines = len(content.splitlines())
        if path != "uv.lock" and lines > limit:
            too_long.append((path, lines))
    assert not too_long, too_long


def case_scaffolded_project_passes_its_own_checks():
    if not shutil.which("uv"):
        print("NOTICE: uv is absent, the checks inside the scaffolded project are skipped")
        return
    # A scaffold of its own: any earlier `uv run` would re-lock a shared one and hide a stale lock.
    with tempfile.TemporaryDirectory() as tmp:
        made = pathlib.Path(tmp, "project")
        assert scaffold(made).returncode == 0
        # --locked first: the renamed uv.lock must still match the renamed pyproject.toml.
        for command in (("uv", "sync", "--locked"), *(line.split() for line in JOBS.values())):
            extra = ["-q"] if command[-1] == "pytest" else []
            done = run(*command, *extra, cwd=made)
            assert done.returncode == 0, (command, output(done))


def case_compose_files_are_valid():
    if not shutil.which("docker") or run("docker", "compose", "version").returncode != 0:
        print("NOTICE: Docker Compose is absent, the compose files are not checked")
        return
    # The scheduler reads `.env` at run time; a fresh project has none, so it is not resolved.
    done = run(
        "docker", "compose", "--env-file", ".env.example",
        "-f", "docker/compose.yaml", "-f", "docker/compose.dev.yaml",
        "config", "--quiet", "--no-env-resolution",
        cwd=project(),
    )
    assert done.returncode == 0, output(done)


def case_gitlab_ci_has_the_jobs_and_the_dockerfile_python():
    made = project()
    text = (made / ".gitlab-ci.yml").read_text()
    dockerfile = (made / "docker" / "Dockerfile").read_text()
    python_images = set(re.findall(r"^FROM (python:\S+)", dockerfile, re.MULTILINE))
    assert set(re.findall(r"image: (python:\S+)", text)) == python_images and len(python_images) == 1
    if not shutil.which("uv"):
        print("NOTICE: uv is absent, .gitlab-ci.yml is not parsed as YAML")
        return
    parse = "import json, yaml; print(json.dumps(yaml.safe_load(open('.gitlab-ci.yml'))))"
    done = run("uv", "run", "python", "-c", parse, cwd=made)
    assert done.returncode == 0, output(done)
    pipeline = json.loads(done.stdout)
    for job, command in JOBS.items():
        assert pipeline[job]["script"] == [command], (job, pipeline.get(job))
        assert pipeline[job]["extends"] == ".python", job
    assert pipeline[".python"]["image"] in python_images
    assert {"template": "Jobs/Secret-Detection.gitlab-ci.yml"} in pipeline["include"]


def main() -> int:
    cases = [value for name, value in sorted(globals().items()) if name.startswith("case_")]
    failed = 0
    try:
        for case in cases:
            try:
                case()
            except Exception as err:  # noqa: BLE001 - every failure is reported, none is swallowed
                failed += 1
                print(f"FAIL: {case.__name__}: {type(err).__name__}: {str(err)[:3000]}")
    finally:
        workspace().cleanup()
    if failed:
        print(f"{failed} of {len(cases)} cases failed")
        return 1
    print(f"PASS: test-sync-template ({len(cases)} cases)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

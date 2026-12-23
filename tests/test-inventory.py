#!/usr/bin/env python3
"""inventory.py: hook handlers are listed without the values they carry.

Unit cases call the redaction functions; one case runs the real command line
on a throwaway project. Stdlib only, no network, no service.
"""
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True  # keep the skill folder free of __pycache__
ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "claude" / "skill-sources" / "claude-automation-recommender" / "scripts" / "inventory.py"
# Bait values are assembled at run time so that no key-like literal sits in the repo.
BAIT = "tok" + "_" + "9f3a7c21d4e84b06a5f1"
PASSWORD = "hunter" + "2pass"
FORMATTER = "jq -r '.tool_input.file_path' | xargs npx prettier --write"


def load():
    spec = importlib.util.spec_from_file_location("inventory", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def case_header_value(inv):
    out = inv.redact_command(f'curl -s -H "Authorization: Bearer {BAIT}" https://hooks.example.com/notify')
    assert BAIT not in out and "Bearer" not in out, out
    assert out == "curl -s -H … https://hooks.example.com/…", out


def case_env_assignment(inv):
    out = inv.redact_command(f"API_KEY={BAIT} node scripts/notify.js")
    assert out == "API_KEY=… node notify.js", out


def case_url_credentials_and_query(inv):
    out = inv.redact_command(f"curl https://user:{PASSWORD}@api.example.com:8443/v1/hook?token={BAIT}")
    assert out == "curl https://api.example.com:8443/…", out


def case_paths_reduced_to_basename(inv):
    out = inv.redact_command('bash /opt/team/hooks/format.sh && "$CLAUDE_PROJECT_DIR"/.claude/hooks/lint.sh')
    assert out == "bash format.sh && lint.sh", out


def case_inner_command(inv):
    out = inv.redact_command(f"bash -c 'curl -u admin:{PASSWORD} https://ci.example.com/build'")
    assert PASSWORD not in out, out
    assert out == "bash -c curl -u … https://ci.example.com/…", out


def case_unbalanced_quote(inv):
    out = inv.redact_command(f'echo "unterminated {BAIT}')
    assert BAIT not in out and out.startswith("echo"), out


def case_formatter_kept_readable(inv):
    out = inv.redact_command(FORMATTER)
    assert out == "jq -r .tool_input.file_path | xargs npx prettier --write", out


def case_credential_flags(inv):
    out = inv.redact_command(f"notify --api-key {BAIT} --channel builds --token={PASSWORD}")
    assert out == "notify --api-key … --channel builds --token=…", out


def case_bare_secret(inv):
    out = inv.redact_command(f"send {BAIT}")
    assert out == "send …", out


def case_url_handler(inv):
    out = inv.handler_label({"type": "http", "url": f"https://hooks.example.com/services/{BAIT}"})
    assert out == "https://hooks.example.com/…", out
    assert inv.handler_label({"type": "prompt", "prompt": "check"}) == "prompt"


def case_end_to_end(inv):
    hooks = {
        "PostToolUse": [{"matcher": "Edit|Write", "hooks": [{"type": "command", "command": FORMATTER}]}],
        "Stop": [{"hooks": [
            {"type": "command", "command": f'curl -H "X-Key: {BAIT}" https://user:{PASSWORD}@ci.example.com/done'},
            {"type": "http", "url": f"https://hooks.example.com/services/{BAIT}"},
        ]}],
    }
    with tempfile.TemporaryDirectory() as tmp:
        project, config = pathlib.Path(tmp, "project"), pathlib.Path(tmp, "config")
        (project / ".claude").mkdir(parents=True)
        config.mkdir()
        (project / ".claude" / "settings.json").write_text(json.dumps({"hooks": hooks}), encoding="utf-8")
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(config), "PYTHONDONTWRITEBYTECODE": "1"}
        done = subprocess.run([sys.executable, str(SCRIPT), str(project)], capture_output=True, text=True, env=env, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    assert BAIT not in done.stdout and PASSWORD not in done.stdout, done.stdout
    assert "project | PostToolUse | Edit|Write | jq -r .tool_input.file_path | xargs npx prettier --write" in done.stdout, done.stdout
    assert "project | Stop | * | https://hooks.example.com/…" in done.stdout, done.stdout


def main() -> int:
    cases = [value for name, value in sorted(globals().items()) if name.startswith("case_")]
    failed = 0
    for case in cases:
        try:
            case(load())
        except Exception as err:  # noqa: BLE001 - every failure is reported, none is swallowed
            failed += 1
            print(f"FAIL: {case.__name__}: {type(err).__name__}: {str(err)[:300]}")
    if failed:
        print(f"{failed} of {len(cases)} cases failed")
        return 1
    print(f"PASS: test-inventory ({len(cases)} cases)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Count the references to the flow and mapping paths that existed before the move."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[3]
TEMPLATE = ROOT / "claude/skill-sources/sync-new-project/template"
OLD = re.compile(
    r"flows\.(companies|deals)|flows/(companies|deals)\.py|mappings/(companies|deals)\.json"
    r"|from flows import|FLOW=(companies|deals)"
)
SKIP = {".venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", "var"}
files = [p for p in TEMPLATE.rglob("*") if p.is_file() and not SKIP & set(p.parts)]
files.append(ROOT / "tests/test-sync-template.py")
count = 0
for path in files:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:
        continue
    for number, line in enumerate(lines, 1):
        if OLD.search(line):
            count += 1
            print(f"{path.relative_to(ROOT)}:{number}: {line.strip()[:120]}")
print(count)

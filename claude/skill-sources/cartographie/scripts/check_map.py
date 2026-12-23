#!/usr/bin/env python3
"""Check a docs/CARTOGRAPHIE.md against the cartographie skill contract.

Usage: python3 check_map.py <path to CARTOGRAPHIE.md> [--no-render] [--allow "<section the user asked for>"]...
Exit 0 when the map passes, 1 otherwise. Prints one line per problem.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

FLOW = re.compile(r"^(flux|flow)\b", re.IGNORECASE)
ALLOWED = re.compile(r"^(contexte|context|vue d'ensemble|overview|outils|tools|sources)$", re.IGNORECASE)
RULES = re.compile(r"^(règles (de synchronisation|du flux)|(synchronization|flow) rules)$", re.IGNORECASE)
MAPPING = re.compile(r"^mapping$", re.IGNORECASE)
CHROME_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
)
MAX_NODES = 12
MERMAID_CLI = "@mermaid-js/mermaid-cli@11.4.2"


def headings(text: str, level: int) -> list[str]:
    text = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    return [m.group(1).strip() for m in re.finditer(rf"^{'#' * level} (.+)$", text, re.MULTILINE)]


def flow_sections(text: str) -> dict[str, str]:
    parts = re.split(r"^## (.+)$", text, flags=re.MULTILINE)
    return {parts[i].strip(): parts[i + 1] for i in range(1, len(parts) - 1, 2) if FLOW.match(parts[i].strip())}


def check_sections(text: str, asked: set[str]) -> list[str]:
    problems = []
    h2 = headings(text, 2)
    for h in h2:
        if not (ALLOWED.match(h) or FLOW.match(h) or h.lower() in asked):
            problems.append(f"section outside the map: '## {h}' (asked for by the user? pass --allow)")
    for wanted in ("contexte|context", "vue d'ensemble|overview", "outils|tools", "sources"):
        if not any(re.match(rf"^({wanted})$", h, re.IGNORECASE) for h in h2):
            problems.append(f"missing section: {wanted}")
    flows = flow_sections(text)
    if not flows:
        problems.append("no flow section ('## Flux 1 · ...')")
    for name, body in flows.items():
        h3 = headings("\n" + body, 3)
        if not any(RULES.match(h) for h in h3):
            problems.append(f"'{name}': no '### Règles de synchronisation' (or '### Règles du flux')")
        if not any(MAPPING.match(h) for h in h3):
            problems.append(f"'{name}': no '### Mapping'")
    return problems


def check_diagrams(blocks: list[str]) -> list[str]:
    if not blocks:
        return ["no Mermaid diagram"]
    problems = []
    nodes = set(re.findall(r"^\s*([A-Za-z][\w]*)\s*[\[({]", blocks[0], re.MULTILINE))
    if len(nodes) > MAX_NODES:
        problems.append(f"overview diagram has {len(nodes)} nodes (keep it to about 10: one node per system)")
    for i, block in enumerate(blocks, 1):
        arrows = re.findall(r"(-->|-\.->|==>)(\|[^|]*\|)?", block)
        unlabeled = sum(1 for _, label in arrows if not label)
        if i == 1 and unlabeled > 1:
            problems.append(f"overview diagram: {unlabeled} arrows without a label")
        if re.search(r"^\s*(style|classDef|linkStyle)\b", block, re.MULTILINE):
            problems.append(f"diagram {i}: styling found (no colors, no styling)")
    return problems


def find_chrome() -> str | None:
    return next((p for p in CHROME_PATHS if os.path.exists(p)), None)


def run_mmdc(src: Path, out: Path, chrome: str, *extra: str) -> subprocess.CompletedProcess[str]:
    """Render one Mermaid source file with mermaid-cli, using the local Chrome (no browser download).

    npx runs from the folder of `src` (a temporary directory in both callers), never from the
    project being mapped: its `node_modules/.bin` and `.npmrc` must not decide what gets executed.
    """
    cfg = src.with_name("pp.json")
    cfg.write_text(json.dumps({"executablePath": chrome, "args": ["--no-sandbox"]}))
    cmd = ["npx", "-y", MERMAID_CLI, "-i", str(src), "-o", str(out), "-p", str(cfg), *extra]
    env = {**os.environ, "PUPPETEER_SKIP_DOWNLOAD": "1"}
    return subprocess.run(cmd, capture_output=True, text=True, timeout=240, env=env, cwd=str(src.parent), check=False)


def render(blocks: list[str]) -> list[str]:
    """Render each block with mermaid-cli when npx and a Chrome binary exist; skip silently otherwise."""
    chrome = find_chrome()
    if not (shutil.which("npx") and chrome):
        print("note: Mermaid not rendered (npx or Chrome missing); syntax unchecked")
        return []
    problems = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, block in enumerate(blocks, 1):
            src = Path(tmp, f"d{i}.mmd")
            src.write_text(block, encoding="utf-8")
            try:
                done = run_mmdc(src, src.with_suffix(".svg"), chrome)
            except subprocess.TimeoutExpired:
                print(f"note: diagram {i} render timed out; syntax unchecked")
                continue
            if done.returncode != 0:
                tail = (done.stderr or done.stdout).strip().splitlines()[-1:] or ["unknown error"]
                problems.append(f"diagram {i} does not render: {tail[0][:200]}")
    return problems


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    text = Path(sys.argv[1]).read_text(encoding="utf-8")
    blocks = re.findall(r"```mermaid\n(.*?)```", text, re.DOTALL)
    asked = {sys.argv[i + 1].lower() for i, a in enumerate(sys.argv[:-1]) if a == "--allow"}
    problems = check_sections(text, asked) + check_diagrams(blocks)
    rendered = "--no-render" not in sys.argv and bool(blocks) and bool(shutil.which("npx") and find_chrome())
    if rendered:
        problems += render(blocks)
    for p in problems:
        print(f"KO: {p}")
    if not problems:
        print(f"OK: {len(flow_sections(text))} flows, {len(blocks)} diagrams ({'rendered' if rendered else 'not rendered'})")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

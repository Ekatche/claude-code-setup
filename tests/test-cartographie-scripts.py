#!/usr/bin/env python3
"""cartographie scripts: what check_map.py and export_pdf.py hand to npx and to Chrome.

No npx, no Chrome, no network: subprocess.run is replaced by a recorder.
Needs the `markdown` package, like export_pdf.py itself:
    uv run --with 'markdown>=3.5' python tests/test-cartographie-scripts.py
"""
import pathlib
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True  # keep the skill folder free of __pycache__
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "claude" / "skill-sources" / "cartographie" / "scripts"))

import check_map  # noqa: E402
import export_pdf  # noqa: E402

CSP = "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:\">"
SVG = '<svg viewBox="0 0 100 50"><g></g></svg>'
MAP = """# Carte

<script>fetch('file:///etc/passwd')</script>

Some <img src="file:///etc/passwd" onerror="leak()"> inline.

| A | B |
|---|---|
| 1 | 2 |

```json
{"a": 1}
```

See <https://example.com/doc>.

MAPDIAGRAM1END
"""


def record(action, write_pdf=False):
    """Run `action` with subprocess.run replaced; return the (command, keyword arguments) pairs it made."""
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        if write_pdf:
            target = next(arg for arg in cmd if arg.startswith("--print-to-pdf="))
            pathlib.Path(target.split("=", 1)[1]).write_bytes(b"%PDF-1.4")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    real = subprocess.run
    subprocess.run = fake_run
    try:
        action()
    finally:
        subprocess.run = real
    return calls


def case_npx_runs_from_the_temporary_directory():
    with tempfile.TemporaryDirectory() as tmp:
        src = pathlib.Path(tmp, "d1.mmd")
        src.write_text("flowchart LR\n  A --> B\n", encoding="utf-8")
        calls = record(lambda: check_map.run_mmdc(src, src.with_suffix(".svg"), "/bin/chrome"))
        cmd, kwargs = calls[0]
        assert kwargs.get("cwd") == str(src.parent), kwargs.get("cwd")  # never print kwargs: it holds the environment
    assert cmd[:3] == ["npx", "-y", check_map.MERMAID_CLI], cmd
    assert re.fullmatch(r"@mermaid-js/mermaid-cli@\d+\.\d+\.\d+", check_map.MERMAID_CLI), check_map.MERMAID_CLI


def case_raw_html_is_printed_as_text():
    page = export_pdf.build_page(MAP, [SVG])
    lower = page.lower()
    assert "<script" not in lower and "<img" not in lower, page
    assert "&lt;script&gt;" in page and "&lt;img src=" in page, page


def case_markdown_features_survive():
    page = export_pdf.build_page(MAP, [SVG])
    assert "<h1>Carte</h1>" in page, page
    assert "<table>" in page and "<td>1</td>" in page, page
    assert "<pre><code" in page, page
    assert '<a href="https://example.com/doc">' in page, page
    assert f"<figure>{SVG}</figure>" in page, page


def case_page_carries_a_restrictive_csp():
    page = export_pdf.build_page(MAP, [SVG])
    assert CSP in page, page[:400]
    assert page.index(CSP) < page.index("<style>"), "CSP must come before any style"


def case_title_cannot_leave_the_style_block():
    page = export_pdf.build_page("# Map</style><script>bad()</script>\n\nBody\n", [])
    lower = page.lower()
    assert lower.count("</style>") == 1, page
    assert "<script" not in lower, page


def case_chrome_prints_with_its_sandbox():
    with tempfile.TemporaryDirectory() as tmp:
        page, out = pathlib.Path(tmp, "map.html"), pathlib.Path(tmp, "map.pdf")
        page.write_text("<p>x</p>", encoding="utf-8")
        calls = record(lambda: export_pdf.print_pdf(page, out, "/bin/chrome"), write_pdf=True)
    cmd = calls[0][0]
    assert cmd[0] == "/bin/chrome" and "--headless=new" in cmd, cmd
    assert not any("no-sandbox" in arg for arg in cmd), cmd


def main() -> int:
    cases = [value for name, value in sorted(globals().items()) if name.startswith("case_")]
    failed = 0
    for case in cases:
        try:
            case()
        except Exception as err:  # noqa: BLE001 - every failure is reported, none is swallowed
            failed += 1
            print(f"FAIL: {case.__name__}: {type(err).__name__}: {str(err)[:200]}")
    if failed:
        print(f"{failed} of {len(cases)} cases failed")
        return 1
    print(f"PASS: test-cartographie-scripts ({len(cases)} cases)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

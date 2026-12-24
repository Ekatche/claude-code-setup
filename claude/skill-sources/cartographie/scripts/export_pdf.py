#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["markdown>=3.5"]
# ///
"""Export a CARTOGRAPHIE.md to a PDF that can be sent to a client or to another team.

Usage: uv run export_pdf.py <path to CARTOGRAPHIE.md> [-o <out.pdf>] [--title "<title>"] [--omit "<section>"]...

The Markdown file stays the source: the PDF is a copy, made again after each change.
--title replaces the first heading (and the page footer), e.g. "Cartographie — <project>".
--omit drops a `##` section from the copy (e.g. Sources, when it only lists repo files).
Needs npx and a Chrome binary (diagrams and printing). Exit 0 when the PDF is written, 1 otherwise.
"""
from __future__ import annotations

import argparse
import datetime
import html
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True  # keep the skill folder free of __pycache__
from check_map import find_chrome, run_mmdc

try:
    import markdown
except ImportError:
    sys.exit("KO: Python package 'markdown' missing. Run this script with `uv run`, which installs it on the fly.")

MERMAID_BLOCK = re.compile(r"```mermaid\n(.*?)```", re.DOTALL)
VIEWBOX_WIDTH = re.compile(r'viewBox="[-\d.]+ [-\d.]+ ([\d.]+) ')
WIDE_DIAGRAM = 900  # px: beyond this a diagram is unreadable on a portrait A4 page
CSP_META = ("<meta http-equiv=\"Content-Security-Policy\" "
            "content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:\">")
LOCAL_LINK = re.compile(r'<a href="(?!https?://|mailto:)[^"]*">(.*?)</a>', re.DOTALL)
CSS = """
@page { size: A4 __ORIENTATION__; margin: 18mm 16mm 20mm;
  @bottom-left { content: "__FOOTER__"; font: 8pt Helvetica, Arial, sans-serif; color: #666; }
  @bottom-right { content: counter(page) " / " counter(pages); font: 8pt Helvetica, Arial, sans-serif; color: #666; } }
body { font: 10pt/1.45 -apple-system, "Helvetica Neue", Helvetica, Arial, sans-serif; color: #111; margin: 0; }
h1 { font-size: 20pt; margin: 0 0 6pt; }
h2 { font-size: 14pt; margin: 20pt 0 6pt; padding-bottom: 3pt; border-bottom: 1px solid #999; break-after: avoid; }
h3 { font-size: 11pt; margin: 14pt 0 4pt; break-after: avoid; }
table { width: 100%; border-collapse: collapse; margin: 6pt 0 10pt; font-size: 8.5pt; }
th, td { border: 1px solid #bbb; padding: 3pt 5pt; text-align: left; vertical-align: top; overflow-wrap: break-word; }
th { background: #eee; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
code { font: 8.5pt Menlo, Consolas, monospace; background: #f3f3f3; padding: 0 2pt; overflow-wrap: anywhere; }
pre { background: #f3f3f3; padding: 6pt; white-space: pre-wrap; }
pre code { background: none; padding: 0; }
figure { margin: 8pt 0 12pt; text-align: center; break-inside: avoid; }
figure svg { max-width: 100%; max-height: 150mm; height: auto; }
figure svg path.flowchart-link { stroke: #222 !important; stroke-width: 1.6px !important; }
"""


def prepare(text: str, title: str | None, omit: list[str]) -> str:
    """Apply --title and --omit to the Markdown text. Raise ValueError when a section to omit is absent."""
    if title:
        text = re.sub(r"^# .+$", lambda _: f"# {title}", text, count=1, flags=re.MULTILINE)
    for name in omit:
        section = re.compile(rf"^## {re.escape(name)}[ \t]*\n.*?(?=^## |\Z)", re.DOTALL | re.MULTILINE | re.IGNORECASE)
        text, found = section.subn("", text, count=1)
        if not found:
            raise ValueError(f'section to omit not found: "{name}"')
    return text


def render_diagrams(text: str, tmp: Path, chrome: str) -> tuple[str, list[str]]:
    """Replace each Mermaid block by a placeholder and return the SVG of each, in order."""
    svgs: list[str] = []

    def swap(match: re.Match[str]) -> str:
        n = len(svgs) + 1
        src = tmp / f"d{n}.mmd"
        src.write_text(match.group(1), encoding="utf-8")
        out = src.with_suffix(".svg")
        done = run_mmdc(src, out, chrome, "--svgId", f"map-d{n}", "--theme", "neutral")
        if done.returncode != 0 or not out.exists():
            tail = (done.stderr or done.stdout).strip().splitlines()[-1:] or ["unknown error"]
            raise RuntimeError(f"diagram {n} does not render: {tail[0][:200]}")
        svgs.append(out.read_text(encoding="utf-8"))
        return f"\n\nMAPDIAGRAM{n}END\n\n"

    return MERMAID_BLOCK.sub(swap, text), svgs


def orientation(svgs: list[str]) -> str:
    """Landscape when a diagram is too wide to stay readable on a portrait page."""
    widths = [float(m.group(1)) for svg in svgs if (m := VIEWBOX_WIDTH.search(svg))]
    return "landscape" if max(widths, default=0) > WIDE_DIAGRAM else "portrait"


def build_page(text: str, svgs: list[str]) -> str:
    """Turn the Markdown (diagrams already swapped) into one printable HTML page.

    The map is written from project content, so raw HTML in it is printed as text, never
    interpreted, and the page forbids scripts and any fetch: it is opened from a file:// URL.
    """
    converter = markdown.Markdown(extensions=["tables", "fenced_code", "sane_lists"])
    converter.preprocessors.deregister("html_block")
    converter.inlinePatterns.deregister("html")
    body = converter.convert(text)
    body = LOCAL_LINK.sub(r"\1", body)  # links to repo files lead nowhere in a PDF
    for n, svg in enumerate(svgs, 1):
        body = body.replace(f"<p>MAPDIAGRAM{n}END</p>", f"<figure>{svg}</figure>")
    heading = re.search(r"^# (.+)$", text, re.MULTILINE)
    title = heading.group(1).strip() if heading else "Cartographie"
    footer = f"{title} · {datetime.date.today().isoformat()}".replace("\\", "\\\\").replace('"', '\\"')
    footer = footer.replace("<", "\\3c ")  # a CSS escape: "</style>" in a title cannot close the style block
    return (f'<!doctype html><html><head><meta charset="utf-8">{CSP_META}<title>{html.escape(title)}</title>'
            f'<style>{CSS.replace("__FOOTER__", footer).replace("__ORIENTATION__", orientation(svgs))}</style>'
            f'</head><body>{body}</body></html>')


def print_pdf(page: Path, out: Path, chrome: str) -> None:
    """Print the HTML page to PDF with headless Chrome. Raise RuntimeError when nothing is produced."""
    cmd = [chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
           f"--print-to-pdf={out}", page.as_uri()]
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
    if done.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        tail = (done.stderr or done.stdout).strip().splitlines()[-1:] or ["unknown error"]
        raise RuntimeError(f"Chrome did not write the PDF: {tail[0][:200]}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Export a CARTOGRAPHIE.md to PDF.")
    parser.add_argument("map")
    parser.add_argument("-o", "--output")
    parser.add_argument("--title")
    parser.add_argument("--omit", action="append", default=[])
    args = parser.parse_args()
    src = Path(args.map)
    out = Path(args.output) if args.output else src.with_suffix(".pdf")
    chrome = find_chrome()
    if not (chrome and shutil.which("npx")):
        print("KO: npx and a Chrome binary are both needed to make the PDF")
        return 1
    try:
        text = prepare(src.read_text(encoding="utf-8"), args.title, args.omit)
        with tempfile.TemporaryDirectory() as tmp:
            text, svgs = render_diagrams(text, Path(tmp), chrome)
            page = Path(tmp, "map.html")
            page.write_text(build_page(text, svgs), encoding="utf-8")
            pdf = Path(tmp, "map.pdf")
            print_pdf(page, pdf, chrome)
            pages = len(re.findall(rb"/Type\s*/Page\b", pdf.read_bytes()))
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(pdf), out)
    except (ValueError, RuntimeError, subprocess.TimeoutExpired) as err:
        print(f"KO: {err}")
        return 1
    print(f"OK: {out} ({pages} pages, {orientation(svgs)}, {len(svgs)} diagrams)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

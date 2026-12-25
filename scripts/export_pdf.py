"""Exportă RAPORT.md în PDF (A4, gata de predat): docs/RAPORT.pdf.

Folosire:  python scripts/export_pdf.py [fișier.md]
Necesită pachetul `markdown` (pip install markdown; nu e o dependență a aplicației) și Microsoft Edge sau
Google Chrome, folosite în mod headless pentru tipărire.
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CSS = """
@page { size: A4; margin: 16mm 15mm; }
body { font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif; font-size: 9.6pt; line-height: 1.38; color: #111; }
h1 { font-size: 16pt; margin: 0 0 4px; } h2 { font-size: 12pt; margin: 12px 0 4px; border-bottom: 1px solid #bbb; }
p, ul, ol { margin: 4px 0; } li { margin: 1px 0; }
table { border-collapse: collapse; width: 100%; margin: 5px 0; font-size: 8.4pt; page-break-inside: avoid; }
th, td { border: 1px solid #bbb; padding: 2px 5px; vertical-align: top; } th { background: #eef1f5; text-align: left; }
code { font-family: Consolas, "Cascadia Mono", monospace; font-size: 8.6pt; background: #f3f3f3; padding: 0 2px; }
pre { background: #f6f8fa; border: 1px solid #ddd; padding: 6px 8px; font-size: 7.8pt; line-height: 1.25; page-break-inside: avoid; }
pre code { background: none; padding: 0; }
"""


def find_browser():
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        if shutil.which(name):
            return shutil.which(name)
    return None


def main():
    try:
        import markdown
    except ImportError:
        sys.exit("Lipsește pachetul `markdown`: pip install markdown")
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "RAPORT.md"
    out_dir = ROOT / "docs"
    out_dir.mkdir(exist_ok=True)
    body = markdown.markdown(src.read_text(encoding="utf-8"), extensions=["tables", "fenced_code"])
    html = out_dir / f"{src.stem}.html"
    html.write_text(f"<!DOCTYPE html><html lang='ro'><head><meta charset='utf-8'><title>{src.stem}</title>"
                    f"<style>{CSS}</style></head><body>{body}</body></html>", encoding="utf-8")
    browser = find_browser()
    if not browser:
        sys.exit(f"Nu am găsit Edge/Chrome. Deschide {html} în browser și tipărește ca PDF.")
    pdf = out_dir / f"{src.stem}.pdf"
    subprocess.run([browser, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={pdf}", html.resolve().as_uri()], check=True, capture_output=True, timeout=120)
    pages = len(re.findall(rb"/Type\s*/Page[^s]", pdf.read_bytes()))
    html.unlink()
    print(f"{pdf.relative_to(ROOT)}: {pages} pagini")


if __name__ == "__main__":
    main()

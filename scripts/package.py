"""Arhiva pentru predare: dist/proiect-meteo.zip, fără secrete și fără fișiere generate local.

Folosire:  python scripts/package.py
Exclude .env, .venv, .cache, __pycache__, dist; oprește-se dacă găsește o cheie API în fișierele incluse.
"""
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
EXCLUDE_DIRS = {".venv", ".cache", "__pycache__", "dist", ".git", ".idea", ".vscode", "node_modules", ".claude"}
EXCLUDE_FILES = {".env", ".DS_Store"}
SECRET = re.compile(r"AIza[0-9A-Za-z_\-]{20,}|AQ\.[0-9A-Za-z_\-]{20,}|mstrl_[0-9A-Za-z_\-]{10,}|sk-[0-9A-Za-z]{20,}|hf_[0-9A-Za-z]{20,}")
TEXT_EXT = {".py", ".md", ".json", ".txt", ".example", ".cmd", ".sh", ".svg", ".toml", ".cfg", ""}


def files():
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT)
        if p.is_dir() or set(rel.parts) & EXCLUDE_DIRS or p.name in EXCLUDE_FILES or p.suffix == ".pyc":
            continue
        yield p, rel


def main():
    leaks = []
    selected = list(files())
    for p, rel in selected:
        if p.suffix in TEXT_EXT or p.name == ".env.example":
            text = p.read_text(encoding="utf-8", errors="ignore")
            leaks += [f"{rel}: {m.group(0)[:8]}…" for m in SECRET.finditer(text)]
    if leaks:
        print("OPRIT: am găsit chei API în fișiere care ar fi fost predate:")
        print("\n".join(f"  - {x}" for x in leaks))
        sys.exit(1)
    DIST.mkdir(exist_ok=True)
    out = DIST / "proiect-meteo.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p, rel in selected:
            z.write(p, Path("proiect-meteo") / rel)
    print(f"{len(selected)} fișiere, fără secrete -> {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()

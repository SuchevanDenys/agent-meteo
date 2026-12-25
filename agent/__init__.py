import sys

# Pe Windows consola folosește adesea cp1251/cp1252, care nu poate afișa diacritice și simboluri (✓, °).
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

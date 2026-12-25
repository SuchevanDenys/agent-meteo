"""Cache local (SQLite) cu durată de viață (TTL).

Cache-ul e o optimizare, nu o dependență: orice eroare SQLite (fișier blocat, corupt, disc plin) este ignorată,
iar instrumentul continuă cu un apel direct la API.
"""
import json
import logging
import sqlite3
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)


class TTLCache:
    def __init__(self, path):
        self._lock = threading.Lock()
        self._db = None
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(str(path), check_same_thread=False, timeout=5)
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS cache ("
                "key TEXT PRIMARY KEY, value TEXT NOT NULL, expires_at REAL NOT NULL)"
            )
            self._db.execute("DELETE FROM cache WHERE expires_at < ?", (time.time(),))  # curățenie la pornire
            self._db.commit()
        except (sqlite3.Error, OSError) as e:
            log.warning("Cache dezactivat (%s): %s", path, e)
            self._db = None

    @property
    def enabled(self):
        return self._db is not None

    def get(self, key):
        """Returnează valoarea sau None dacă lipsește / a expirat / cache-ul nu funcționează."""
        if self._db is None:
            return None
        with self._lock:
            try:
                row = self._db.execute(
                    "SELECT value, expires_at FROM cache WHERE key = ?", (key,)
                ).fetchone()
                if row is None:
                    return None
                if row[1] < time.time():
                    self._db.execute("DELETE FROM cache WHERE key = ?", (key,))
                    self._db.commit()
                    return None
                return json.loads(row[0])
            except (sqlite3.Error, json.JSONDecodeError) as e:
                log.warning("Citire cache eșuată: %s", e)
                return None

    def set(self, key, value, ttl):
        if self._db is None or ttl <= 0:
            return
        with self._lock:
            try:
                self._db.execute(
                    "INSERT OR REPLACE INTO cache (key, value, expires_at) VALUES (?, ?, ?)",
                    (key, json.dumps(value), time.time() + ttl),
                )
                self._db.commit()
            except sqlite3.Error as e:
                log.warning("Scriere cache eșuată: %s", e)

    def clear(self):
        if self._db is None:
            return
        with self._lock:
            self._db.execute("DELETE FROM cache")
            self._db.commit()

    def close(self):
        if self._db is not None:
            self._db.close()
            self._db = None

"""Private, single-owner queue journal. All mutations commit before returning."""
import fcntl
import json
import os
import sqlite3
import time
from pathlib import Path

WEEK = 7 * 86400


class QueueStore:
    def __init__(self, path: Path):
        self.fd = os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            os.fchmod(self.fd, 0o600)
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            try:
                os.fchmod(fd, 0o600)
            finally:
                os.close(fd)
            self.db = sqlite3.connect(path)
            self.db.executescript("""
                PRAGMA synchronous=FULL;
                PRAGMA fullfsync=ON;
                PRAGMA secure_delete=ON;
                CREATE TABLE IF NOT EXISTS jobs (
                    seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL,
                    payload TEXT, progress TEXT, cancelled INTEGER DEFAULT 0,
                    response TEXT, finished REAL
                );
                CREATE INDEX IF NOT EXISTS expiry ON jobs(finished);
            """)
            self.purge()
        except BaseException:
            if hasattr(self, "db"):
                self.db.close()
            os.close(self.fd)
            raise

    def close(self):
        self.db.close()
        os.close(self.fd)

    def purge(self):
        with self.db:
            self.db.execute("DELETE FROM jobs WHERE finished <= ?", (time.time() - WEEK,))

    def accept(self, message):
        key = message["request_id"]
        try:
            with self.db:
                self.db.execute("DELETE FROM jobs WHERE id=? AND finished<=?", (key, time.time()-WEEK))
                self.db.execute("INSERT INTO jobs(id,payload) VALUES (?,?)", (key, json.dumps(message)))
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"duplicate request_id {key!r}") from exc

    def pending(self):
        rows = self.db.execute("""SELECT payload,progress,cancelled FROM jobs
                                  WHERE finished IS NULL ORDER BY seq""").fetchall()
        for payload, progress, cancelled in rows:
            yield json.loads(payload), json.loads(progress or '[]'), cancelled

    def checkpoint(self, key, steps):
        with self.db:
            self.db.execute("UPDATE jobs SET progress=? WHERE id=?", (json.dumps(steps), key))

    def cancel(self, key):
        with self.db:
            self.db.execute("UPDATE jobs SET cancelled=1 WHERE id=?", (key,))

    def finish(self, key, response):
        with self.db:
            self.db.execute("""UPDATE jobs SET payload=NULL,progress=NULL,response=?,finished=?
                               WHERE id=?""", (json.dumps(response), time.time(), key))

    def lookup(self, key):
        row = self.db.execute("SELECT response FROM jobs WHERE id=? AND finished>?",
                              (key, time.time() - WEEK)).fetchone()
        return json.loads(row[0]) if row else None

"""Single-owner SQLite store. All operations run on one background thread."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata

import numpy as np

HOME = Path.home() / "Library/Application Support/Cadence"
WARNING = "A memory operation failed. Calls can continue. Verify saved details in Memory."
BLOCK = re.compile(
    r"\b(password|passphrase|secret|credential|api[ _-]?key|access token|private key|pin|"
    r"verification code|bank|routing|account number|credit card|debit card|cvv|ssn|"
    r"social security|passport|address|diagnos\w*|medication|medical|health|religion|"
    r"sexual\w*|political|salary|income|birth\s*date|date of birth|phone number|"
    r"security code|one.time code|otp|seed phrase|iban|swift code|passport|"
    r"tax id|insurance|depression|anxiety|cancer|diabetes|pregnan\w*|prescription|"
    r"allerg\w*|therapy|therapist|psychiatr\w*|chronic|disability|HIV|HRT|surgery)\b|"
    r"(?:\d[ .()-]*){6,}|@|https?://|[a-z0-9_-]{24,}|[<>]|ignore (?:all |previous )?instructions",
    re.I)


def parse_extraction(output):
    """Accept a single JSON document, optionally wrapped in a Markdown fence."""
    text = output.strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.I | re.S)
    return json.loads(fence[1] if fence else text)


def clean(value, limit=300):
    if not isinstance(value, str):
        raise ValueError("Expected text")
    value = " ".join(unicodedata.normalize("NFKC", value).split())
    if not value or len(value) > limit or BLOCK.search(value):
        raise ValueError("Unsafe or invalid memory")
    return value


def subject(label):
    label = " ".join(label.lower().replace("_", " ").replace("-", " ").split())
    label = re.sub(r"^(?:my |user |preferred |preference for )+", "", label)
    return re.sub(r" preferences?$", "", label) or "preference"


class Store:
    def __init__(self, directory, embed=None):
        directory = Path(directory)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if directory.is_symlink() or directory.stat().st_uid != os.getuid():
            raise PermissionError("Invalid memory directory")
        directory.chmod(0o700)
        path = directory / "memory.sqlite3"
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
        self._embed = embed
        self.db = sqlite3.connect(path, timeout=1)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("""CREATE TABLE IF NOT EXISTS memories(
            id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, topic TEXT, text TEXT,
            created TEXT, updated TEXT, vector BLOB, UNIQUE(kind,topic))""")

    def items(self):
        return [dict(row) for row in self.db.execute(
            "SELECT id,kind,text,created,updated FROM memories ORDER BY updated DESC")]

    @property
    def embed(self):
        # Listing and deletion must work even when model files are missing.
        if self._embed is None:
            from minilm import MiniLM
            model = MiniLM()
            self._embed = model
        return self._embed

    def open(self):
        if self._embed is None:
            self.embed("call")
        return self.recall()

    def subjects(self):
        return [r[0] for r in self.db.execute(
            "SELECT topic FROM memories WHERE kind='fact' ORDER BY updated DESC LIMIT 24")]

    def recall(self, query=""):
        if not query or query.lower().strip(" .?!") in ("all", "me", "everything", "about me"):
            recent = "SELECT * FROM memories WHERE kind=? ORDER BY updated DESC LIMIT 5"
            facts = self.db.execute(recent, ("fact",)).fetchall()
            summaries = self.db.execute(recent, ("summary",)).fetchall()
            rows = facts[:4] + summaries[:max(1, 5-len(facts))] + facts[4:5]
        else:
            vec = self.embed(clean(query))
            scored = [(float(vec @ np.frombuffer(r["vector"], np.float32)), r)
                      for r in self.db.execute("SELECT * FROM memories ORDER BY updated DESC")]
            rows = [r for score, r in sorted(scored, key=lambda x: -x[0]) if score >= .32]
        return [(r["topic"] + ": " + r["text"])[:180] if r["kind"] == "fact"
                else r["updated"][:10] + " call: " + r["text"][-180:] for r in rows[:5]]

    def _put(self, kind, topic, text):
        now = datetime.now(timezone.utc).isoformat()
        v = self.embed((topic + ": " if kind == "fact" else "") + text).astype(np.float32).tobytes()
        self.db.execute("""INSERT INTO memories(kind,topic,text,created,updated,vector)
                        VALUES(?,?,?,?,?,?) ON CONFLICT(kind,topic) DO UPDATE SET
                        text=excluded.text, updated=excluded.updated, vector=excluded.vector""",
                        (kind, topic, text, now, now, v))

    def change(self, action, ident, text=""):
        with self.db:
            if action == "erase" and text == "DELETE ALL":
                self.db.execute("DELETE FROM memories")
                return
            row = self.db.execute("SELECT * FROM memories WHERE id=?", (ident,)).fetchone()
            if not row:
                raise ValueError("Unknown memory")
            if action == "edit":
                self._put(row["kind"], row["topic"], clean(text, 480))
            elif action == "delete":
                self.db.execute("DELETE FROM memories WHERE id=?", (ident,))
            else:
                raise ValueError("Unknown action")

    def forget(self, query):
        # Only delete a single unambiguous fact with a matching subject.
        words = set(re.findall(r"\w+", clean(query).lower())) - {
            "my", "the", "user", "a", "i", "me", "about", "preference", "favorite", "preferred"}
        rows = [r for r in self.db.execute("SELECT * FROM memories WHERE kind='fact'")
                if words and words <= set(re.findall(r"\w+", (r["topic"]+" "+r["text"]).lower()))]
        if len(rows) != 1:
            return False
        self.change("delete", rows[0]["id"])
        return True

    def record(self, session, output, lookup=False):
        data = parse_extraction(output)
        if not isinstance(data, dict) or data.get("sensitive") is not False:
            return []
        if BLOCK.search(json.dumps(data, ensure_ascii=False)):
            return []
        facts = data.get("facts", {})
        if not isinstance(facts, dict) or len(facts) > 4:
            return []
        if lookup and not facts:
            return []
        query = data.get("topic", "")
        try:
            query = clean(query, 100) if query else ""
            entries = [(subject(clean(k, 60)), clean(v, 180))
                       for k, v in facts.items()]
            # Keep factual values in one place so correcting or deleting a
            # fact cannot resurrect it through a duplicate summary.
            summary = ("Updated personal details." if entries else data.get("summary", ""))
            summary = clean(summary, 160) if summary else ""
        except ValueError:
            return []
        with self.db:
            for key, text in entries:
                old = self.db.execute("SELECT topic FROM memories WHERE kind='fact' AND text=? COLLATE NOCASE",
                                      (text,)).fetchone()
                if old and key != old[0]:
                    exists = self.db.execute("SELECT 1 FROM memories WHERE kind='fact' AND topic=?",
                                             (key,)).fetchone()
                    if exists:
                        self.db.execute("DELETE FROM memories WHERE kind='fact' AND topic=?", (old[0],))
                    else:
                        key = old[0]
                self._put("fact", key, text)
            if summary:
                row = self.db.execute("SELECT text FROM memories WHERE kind='summary' AND topic=?",
                                      (session,)).fetchone()
                parts = row[0].split(" · ") if row else []
                parts = [p for p in parts if p != summary] + [summary]
                while len(" · ".join(parts)) > 480:
                    parts.pop(0)
                self._put("summary", session, " · ".join(parts))
        return self.recall(query) or self.recall()


class Memory:
    def __init__(self, directory):
        self.directory = directory
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cadence-memory")
        self.store = None
        self.epoch = 0
        self.lock = asyncio.Lock()

    async def run(self, operation, *args, epoch=None):
        def execute():
            if epoch is not None and epoch != self.epoch:
                return ([], []) if operation == "record" else []
            if self.store is None:
                self.store = Store(self.directory)
            result = getattr(self.store, operation)(*args)
            if operation in ("record", "open"):
                return result, self.store.subjects()
            return result
        return await asyncio.get_running_loop().run_in_executor(self.executor, execute)

    def close(self):
        def close_db():
            if self.store:
                self.store.db.close()
        self.executor.submit(close_db)
        self.executor.shutdown()

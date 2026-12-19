"""Single-owner SQLite store. All operations run on one background thread."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import heapq
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata
import tempfile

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


AFFECT = re.compile(r"\b(?:emotions?|moods?|feelings?|tone of voice|emotional state|"
                    r"happy|sad(?:ness)?|excited|excitement|angry|upset|frustrated|"
                    r"frustration|nervous|lonely|anxious|distressed|cheerful)\b", re.I)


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
    label = re.sub(r" preferences?$", "", label) or "preference"
    if label in {"caller name", "speaker name", "user's name", "display name", "what to call me"}:
        return "name"
    return label


def name_query(query):
    return subject(query.strip(" .?!")) in {
        "name", "first name", "what is my name", "what's my name", "who am i",
        "what do you call me", "what should you call me",
    }


class Store:
    def __init__(self, directory, embed=None):
        directory = Path(directory)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if directory.is_symlink() or directory.stat().st_uid != os.getuid():
            raise PermissionError("Invalid memory directory")
        directory.chmod(0o700)
        path = directory / "memory.sqlite3"
        existed = path.exists() and path.stat().st_size > 0
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
        self._embed = embed
        self.db = sqlite3.connect(path, timeout=1)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("PRAGMA foreign_keys=ON")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if existed and version < 6:
            fd, backup = tempfile.mkstemp(prefix="pre-phase-6-", suffix=".sqlite3", dir=directory)
            os.close(fd)
            copy = sqlite3.connect(backup)
            try:
                self.db.backup(copy)
                if copy.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise sqlite3.DatabaseError("Invalid migration backup")
            finally:
                copy.close()
        self.db.execute("""CREATE TABLE IF NOT EXISTS memories(
            id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, topic TEXT, text TEXT,
            created TEXT, updated TEXT, vector BLOB, UNIQUE(kind,topic))""")

        if version < 6:
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                self.db.execute("""CREATE TABLE IF NOT EXISTS reviewed(
                    a INTEGER REFERENCES memories(id) ON DELETE CASCADE,
                    b INTEGER REFERENCES memories(id) ON DELETE CASCADE,
                    decision TEXT NOT NULL, PRIMARY KEY(a,b))""")
                self.db.execute("""CREATE TRIGGER IF NOT EXISTS review_changed AFTER UPDATE ON memories
                    WHEN OLD.text != NEW.text OR OLD.topic != NEW.topic
                    BEGIN DELETE FROM reviewed WHERE a=NEW.id OR b=NEW.id; END""")
                self.deduplicate()
                self.db.execute("PRAGMA user_version=6")

    @staticmethod
    def canonical(text):
        return " ".join(unicodedata.normalize("NFKC", text).casefold().split())

    def deduplicate(self):
        seen = set()
        rows = self.db.execute("SELECT id,topic,text FROM memories WHERE kind='fact' ORDER BY updated DESC,id DESC").fetchall()
        for row in rows:
            key = subject(self.canonical(row["topic"])), self.canonical(row["text"])
            if key in seen:
                self.db.execute("DELETE FROM memories WHERE id=?", (row["id"],))
            seen.add(key)

    def suggestions(self):
        rows = self.db.execute("SELECT * FROM memories WHERE kind='fact' ORDER BY updated DESC,id DESC").fetchall()
        ignored = {tuple(r) for r in self.db.execute("SELECT a,b FROM reviewed")}
        if len(rows) < 2:
            return []
        vectors = np.stack([np.frombuffer(row["vector"], np.float32) for row in rows])
        vectors /= np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
        canonical = [self.canonical(row["text"]) for row in rows]

        def candidates():
            for i, left in enumerate(rows[:-1]):
                scores = vectors[i+1:] @ vectors[i]
                for j in np.flatnonzero(scores >= .88):
                    right = rows[i+1+j]
                    if tuple(sorted((left["id"], right["id"]))) in ignored:
                        continue
                    if canonical[i] == canonical[i+1+j]:
                        continue
                    yield dict(first=left["id"], second=right["id"],
                               firstUpdated=left["updated"], secondUpdated=right["updated"],
                               score=min(1., float(scores[j])))

        # Keep only the review page in memory even if many pairs are similar.
        return heapq.nlargest(50, candidates(), key=lambda p: p["score"])

    def review(self, action, pair, text):
        if not isinstance(pair, dict) or action not in ("keep", "dismiss", "merge"):
            raise ValueError("Invalid review")
        keys = ("first", "second", "firstUpdated", "secondUpdated")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if not any(all(p[k] == pair.get(k) for k in keys) for p in self.suggestions()):
                raise ValueError("Suggestion changed. Refresh memory.")
            a, b = pair["first"], pair["second"]
            if action == "merge":
                topic = self.db.execute("SELECT topic FROM memories WHERE id=?", (a,)).fetchone()[0]
                self._put("fact", topic, clean(text, 480))
                self.db.execute("DELETE FROM memories WHERE id=?", (b,))
                self.deduplicate()
            else:
                self.db.execute("INSERT INTO reviewed VALUES (?,?,?)", (*sorted((a,b)), action))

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
        # Identity must survive recency eviction and unrelated semantic searches.
        # Never infer it from a summary, a contact, or the assistant's name.
        caller = self.db.execute(
            "SELECT text FROM memories WHERE kind='fact' AND topic='name'").fetchone()
        pinned = ["Caller name: " + caller["text"]] if caller else []
        if name_query(query):
            return pinned
        if not query or query.lower().strip(" .?!") in ("all", "me", "everything", "about me"):
            recent = "SELECT * FROM memories WHERE kind=? ORDER BY updated DESC LIMIT 5"
            facts = self.db.execute(recent, ("fact",)).fetchall()
            summaries = self.db.execute(recent, ("summary",)).fetchall()
            facts = [r for r in facts if subject(r["topic"]) != "name"]
            # Keep the recent summary slot even when the name is old.
            slots = 4 - len(pinned)
            rows = facts[:slots] + summaries[:max(1, slots+1-len(facts))] + facts[slots:]
        else:
            vec = self.embed(clean(query))
            scored = [(float(vec @ np.frombuffer(r["vector"], np.float32)), r)
                      for r in self.db.execute("SELECT * FROM memories ORDER BY updated DESC")]
            rows = [r for score, r in sorted(scored, key=lambda x: -x[0]) if score >= .32]
            rows = [r for r in rows if r["kind"] != "fact" or subject(r["topic"]) != "name"]
        return pinned + [(r["topic"] + ": " + r["text"])[:180] if r["kind"] == "fact"
                else r["updated"][:10] + " call: " + r["text"][-180:] for r in rows[:5-len(pinned)]]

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
                self.deduplicate()
            elif action == "delete":
                self.db.execute("DELETE FROM memories WHERE id=?", (ident,))
            else:
                raise ValueError("Unknown action")

    def forget(self, query):
        if subject(clean(query).strip(" .?!")) == "name":
            with self.db:
                return bool(self.db.execute(
                    "DELETE FROM memories WHERE kind='fact' AND topic='name'").rowcount)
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
                       for k, v in facts.items() if not AFFECT.search(k.replace("_", " "))]
            entries = [(k, v) for k, v in entries if not AFFECT.search(v)]
            # Recall questions are never evidence for a name change. Require
            # an explicit correction to replace an existing name.
            if lookup or (data.get("rename") is not True and self.db.execute(
                    "SELECT 1 FROM memories WHERE kind='fact' AND topic='name'").fetchone()):
                entries = [(k, v) for k, v in entries if k != "name"]
            if lookup and not entries:
                return []
            # Keep factual values in one place so correcting or deleting a
            # fact cannot resurrect it through a duplicate summary.
            summary = ("Updated personal details." if entries else data.get("summary", ""))
            summary = clean(summary, 160) if summary else ""
            if AFFECT.search(summary):
                summary = ""
        except ValueError:
            return []
        with self.db:
            for key, text in entries:
                old = self.db.execute("SELECT topic FROM memories WHERE kind='fact' AND text=? COLLATE NOCASE",
                                      (text,)).fetchone()
                if old and key != old[0] and "name" not in (key, old[0]):
                    exists = self.db.execute("SELECT 1 FROM memories WHERE kind='fact' AND topic=?",
                                             (key,)).fetchone()
                    if not exists:
                        key = old[0]
                self._put("fact", key, text)
            if entries:
                self.deduplicate()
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

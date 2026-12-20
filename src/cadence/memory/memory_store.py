"""Single-owner SQLite store. All operations run on one background thread."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import heapq
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata
import tempfile

import numpy as np

from src.cadence import features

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
    if label in {"identity", "first name", "full name", "nickname", "alias", "given name", "caller name", "speaker name", "user's name", "display name", "what to call me"}:
        return "name"
    return label


def name_query(query):
    return subject(query.strip(" .?!")) in {
        "name", "first name", "what is my name", "what's my name", "who am i",
        "what do you call me", "what should you call me",
    }


@dataclass(frozen=True)
class WriteResult:
    facts: int = 0
    summary: bool = False
    rejected: int = 0
    query: str = ""
    pending: int = 0
    reinforced: int = 0


IDENTITY = re.compile(r"\b(?:my name|(?:user|caller|speaker)(?:'s)? (?:name|is named|goes by)|"
                      r"call me|introduced (?:myself|themselves|himself|herself)|nickname|preferred name|"
                      r"addressed as|goes by|introductions?)\b", re.I)
TRIVIAL = re.compile(r"\b(?:small talk|greetings?|greeted|pleasantries|casual chat|"
                     r"said (?:hi|hello)|says (?:hi|hello)|how are you|good morning|"
                     r"asks? (?:how they like|what they prefer|about (?:their|my) preferences)|"
                     r"thanks|hello|goodbye|currently feeling|tired|hungry)\b|^(?:hi|hey|bye)\b", re.I)


# Match descriptions of empty turns, not discussions about sounds or music.
EMPTY_TURN = re.compile(
    r"^(?:(?:the )?(?:user|caller|speaker) (?:gives?|gave|produces?|produced|makes?|made|"
    r"offers?|offered|responds? with|replies with|utters?|uttered) )?(?:an? )?"
    r"(?:(?:short|sharp|brief|single|low(?:-pitched)?|soft|drawn-out|unintelligible|"
    r"muffled|murmured|non[- ]?verbal|offhand|quiet|simple|audible|huffing|conversational turn with a),? )*"
    r"(?:hum(?:ming)?|murmur|utterance|exhalation|breath|sigh|cough|grunt|"
    r"throat-clearing|hissing|vocal sound|affirmative (?:reply|response|hum)|acknowledg(?:e)?ment|mm[- ]?hmm?|uh[- ]?huh|yes|okay|ok)"
    r"(?: sound)?(?: of (?:acknowledgment|a prior statement)| and a short spoken phrase)?"
    r"(?:,? with no [^.]*|(?: is heard)? at the start of the audio)?[.!?]*$|"
    r"^(?:user|caller) clears? their throat(?: at the start of the audio)?\.?$|"
    r"^(?:user|caller) gives a brief, low-key reply indicating nothing significant is happening\.?$|"
    r"^no (?:explicit )?(?:spoken )?(?:facts(?: or preferences)?|words|content|speech)"
    r"(?: (?:were |was )?(?:stated|heard|detected|provided)(?: in the audio)?)?\.?$",
    re.I)


def conversation_summary(text):
    return " · ".join(part for part in text.split(" · ") if not EMPTY_TURN.fullmatch(part.strip()))


def priority(row, now):
    days = max(0, (now - datetime.fromisoformat(row["lastMentioned"]).replace(tzinfo=timezone.utc)).total_seconds()/86400)
    half = {"plan": 30, "summary": 14}.get(row["category"], 180)
    return (.4 * row["importance"] + .25 * min(row["mentions"]/5, 1)
            + .2 * 2 ** (-days/half) + .15 * row["confidence"])


def metric(value):
    if type(value) not in (int, float) or not 0 <= value <= 1:
        raise ValueError("Invalid memory score")
    return value


def search_words(text):
    return set(re.findall(r"\w+", text.casefold())) - {
        "my", "me", "the", "is", "for", "about", "what", "a", "i", "do", "you", "user",
        "preference", "preferences", "favorite", "preferred", "likes", "prefers", "and", "of",
    }


def conversation_words(text):
    # MiniLM can miss a broad query against a multi-topic summary. Include
    # ordinary English plural variants without changing fact-correction rules.
    words = search_words(text) - {"out", "to", "from", "in", "on", "at", "with"}
    return {w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith(("ss", "us", "is"))
            else w for w in words}


PERIOD_PATTERNS = (
    ("two_calls_ago", r"\b(?:two|2) (?:calls?|conversations?|chats?) ago\b"),
    ("last_week", r"\b(?:last|previous) week\b"),
    ("yesterday", r"\byesterday\b"),
    ("today", r"\btoday\b"),
    ("last_call", r"\b(?:last|previous|prior|latest|most recent) (?:call|time|conversation|discussion|chat|session)\b"),
    ("history", r"\b(?:when did we|previous calls|prior conversations|past conversations|call history)\b"),
)
PERIODS = {key for key, _ in PERIOD_PATTERNS} | ({"resume"} if features.CONTINUITY else set())


def lookup_intent(query, period=""):
    """Support legacy subject strings and structured time filters."""
    if period and period not in PERIODS:
        raise ValueError("Unknown conversation period")
    text = query.lower().replace("_", " ").strip(" .?!")
    for key, pattern in PERIOD_PATTERNS:
        if re.search(pattern, text):
            period = period or key
            text = re.sub(pattern, " ", text)
    if not period:
        return "", query
    text = re.sub(r"\b(?:what|did|do|can|could|tell|recall|remember|summarize|summary|"
                  r"we|you|me|my|our|the|in|on|from|at|during|of|about|all|please|"
                  r"talk|talked|discuss|discussed|mention|mentioned|continue|topics?|"
                  r"calls?|conversations?|discussions?|chats?|previous|time)\b", " ", text)
    return period, " ".join(text.split()).strip(" .,?!")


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
        if version > 8:
            raise ValueError("Unsupported memory version")
        if existed and version < 8:
            fd, backup = tempfile.mkstemp(prefix={7: "pre-phase-6.7-", 6: "pre-phase-6.3-"}.get(version, "pre-phase-6-"), suffix=".sqlite3", dir=directory)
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

        if version < 7:
            self._migrate()
        if version < 8:
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                if "title" not in {r[1] for r in self.db.execute("PRAGMA table_info(memories)")}:
                    self.db.execute("ALTER TABLE memories ADD COLUMN title TEXT")
                self.db.execute("""CREATE TRIGGER IF NOT EXISTS clear_title AFTER UPDATE OF text ON memories
                    WHEN OLD.text != NEW.text BEGIN UPDATE memories SET title=NULL WHERE id=NEW.id; END""")
                self.db.execute("PRAGMA user_version=8")

    def _migrate(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            columns = {r[1] for r in self.db.execute("PRAGMA table_info(memories)")}
            for spec in ("category TEXT DEFAULT 'fact'", "importance REAL DEFAULT .5",
                         "confidence REAL DEFAULT .65", "mentions INTEGER DEFAULT 0",
                         "lastMentioned TEXT", "confirmed INTEGER DEFAULT 0",
                         "pinned INTEGER DEFAULT 0", "archived INTEGER DEFAULT 0"):
                if spec.split()[0] not in columns:
                    self.db.execute("ALTER TABLE memories ADD COLUMN " + spec)
            self.db.execute("""CREATE TABLE IF NOT EXISTS mentions(
                memory INTEGER REFERENCES memories(id) ON DELETE CASCADE,
                session TEXT, PRIMARY KEY(memory,session))""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS pending(
                id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT, text TEXT, category TEXT,
                importance REAL, confidence REAL, updated TEXT, session TEXT, UNIQUE(topic,text))""")
            self.db.execute("""CREATE TRIGGER IF NOT EXISTS discard_proposals AFTER DELETE ON memories
                WHEN OLD.kind='fact' BEGIN DELETE FROM pending WHERE topic=OLD.topic; END""")
            self.db.execute("UPDATE memories SET lastMentioned=updated WHERE lastMentioned IS NULL")
            self.db.execute("UPDATE memories SET category='summary' WHERE kind='summary'")
            rows = self.db.execute("SELECT * FROM memories").fetchall()
            names = [r for r in rows if r["kind"] == "fact" and
                     (subject(r["topic"]) == "name" or IDENTITY.search(r["text"]))]
            for r in names:
                self.db.execute("DELETE FROM memories WHERE id=?", (r["id"],))
            for r in names:
                self.db.execute("""INSERT OR IGNORE INTO pending(topic,text,category,importance,confidence,updated)
                    VALUES('name',?,'identity',1,.65,?)""", (r["text"], r["updated"]))
            for r in rows:
                if (IDENTITY.search(r["text"]) or (r["kind"] == "summary" and
                        (TRIVIAL.search(r["text"]) or r["text"] == "Updated personal details.")) or any(self.canonical(n["text"]) in self.canonical(r["text"])
                                                     for n in names)):
                    self.db.execute("UPDATE memories SET archived=1 WHERE id=?", (r["id"],))
            self.db.execute("PRAGMA user_version=7")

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
        rows = self.db.execute("SELECT * FROM memories WHERE kind='fact' AND archived=0 AND category!='identity' ORDER BY updated DESC,id DESC").fetchall()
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

    def next_title(self):
        for row in self.db.execute("""SELECT id,updated,text FROM memories
                WHERE kind='summary' AND archived=0 AND title IS NULL ORDER BY updated DESC"""):
            text = conversation_summary(row["text"])
            if text and not any(p.search(text) for p in (IDENTITY, BLOCK, TRIVIAL)):
                return row["id"], row["updated"], text

    def save_title(self, ident, updated, candidate):
        # Empty string records a failed attempt. Never overwrite a later edit.
        with self.db:
            row = self.db.execute("""SELECT text FROM memories WHERE id=? AND updated=?
                AND kind='summary' AND archived=0 AND title IS NULL""", (ident, updated)).fetchone()
            if not row:
                return False
            text = conversation_summary(row["text"])
            try:
                title = clean(candidate.strip().strip('"“”').rstrip("."), 80)
                shorter = re.sub(r" discussions?$", "", title, flags=re.I)
                if len(shorter.split()) >= 3:
                    title = shorter
                words = re.findall(r"\w+", title)
                if (not 3 <= len(words) <= 7 or re.search(r"[<>#{}\[\]]", title)
                        or re.search(r"\b(user|caller|assistant|summary|title)\b", title, re.I)
                        or IDENTITY.search(title) or not conversation_words(title) & conversation_words(text)):
                    raise ValueError()
            except (ValueError, AttributeError):
                title = ""
            self.db.execute("UPDATE memories SET title=? WHERE id=?", (title, ident))
            return bool(title)

    def items(self, include_pending=False):
        rows = [dict(row) for row in self.db.execute("""SELECT id,kind,text,title,created,updated,
            category,importance,confidence,mentions,lastMentioned,confirmed,pinned,archived
            FROM memories ORDER BY pinned DESC,updated DESC""")]
        # Retain original text for search, review and editing.
        for row in rows:
            if not features.TITLES or not row["title"]:
                row.pop("title")
            if row["kind"] == "summary":
                row["recentText"] = conversation_summary(row["text"])
        if include_pending:
            rows.extend(dict(row) for row in self.db.execute("""SELECT -p.id id,'pending' kind,
                p.text,p.updated created,p.updated,p.category,p.importance,p.confidence,
                m.text AS current FROM pending p LEFT JOIN memories m
                ON m.kind='fact' AND m.topic=p.topic ORDER BY p.updated DESC"""))
        return rows

    @property
    def embed(self):
        # Listing and deletion must work even when model files are missing.
        if self._embed is None:
            from src.cadence.memory.minilm import MiniLM
            model = MiniLM()
            self._embed = model
        return self._embed

    def open(self, query="", excluded=()):
        if self._embed is None:
            self.embed("call")
        # Reserve one summary even after a background save changes relevance.
        notes = self.recall(excluded=excluded)
        if query:
            matches = self.recall(query, excluded)
            # Keep identity and the latest summary. Fill the other slots with facts.
            pins = {self._note(r) for r in self._available(excluded) if r["pinned"]}
            fixed = [n for n in notes if n.startswith(("Caller name: ", "Latest saved ")) or n in pins]
            facts = [n for n in matches + notes if " call: " not in n]
            notes = list(dict.fromkeys(fixed + facts))[:5]
        return notes

    def subjects(self):
        return [r[0] for r in self.db.execute(
            "SELECT topic FROM memories WHERE kind='fact' AND archived=0 ORDER BY updated DESC LIMIT 64")]

    def _available(self, excluded):
        available = []
        for row in self.db.execute("""SELECT * FROM memories WHERE archived=0
                AND category!='identity' AND NOT(kind='fact' AND topic='name')
                ORDER BY created DESC,id DESC"""):
            if row["kind"] == "summary":
                if row["topic"] in excluded:
                    continue
                text = conversation_summary(row["text"])
                if not text:
                    continue
                if text != row["text"]:
                    row = dict(row, text=text, vector=None)
            available.append(row)
        return available

    @staticmethod
    def _note(row):
        if row["kind"] == "fact":
            return (row["topic"] + ": " + row["text"])[:180]
        local = datetime.fromisoformat(row["created"]).astimezone()
        return f"{local:%Y-%m-%d %H:%M} call: {row['text']}"

    def _rank(self, rows, topic, now):
        terms = conversation_words(topic)
        vec = self.embed(clean(topic))
        ranked = []
        for row in rows:
            fact = row["kind"] == "fact"
            label = conversation_words(row["topic"]) if fact else set()
            words = label | conversation_words(row["text"])
            overlap = len(terms & words) / max(1, len(terms))
            vector = self.embed(row["text"]) if row["vector"] is None else np.frombuffer(row["vector"], np.float32)
            similarity = float(vec @ vector)
            if not overlap and similarity < .32:
                continue
            # Lexical matches take precedence. Preserve creation order on ties.
            exact = bool(terms and terms == label)
            score = similarity + .15 * priority(row, now) + .1 * row["pinned"]
            ranked.append(((exact, overlap == 1, overlap, score), row))
        ranked.sort(key=lambda item: item[0], reverse=True)
        quality = "none"
        if ranked:
            quality = "match" if ranked[0][0][1] else "related"
        return [r for _, r in ranked], quality

    def lookup(self, query, excluded=(), period="", now=None, preloaded=()):
        now = now or datetime.now(timezone.utc)
        period, topic = lookup_intent(query, period)
        if period == "last_call" and not topic and not features.CONTINUITY:
            for note in preloaded:
                if note.startswith("Latest saved "):
                    saved = note.removeprefix("Latest saved ")
                    when = datetime.fromisoformat(saved[:10])
                    return dict(period=period, quality="match", notes=[saved],
                                saved_date=f"{when:%B} {when.day}, {when.year}")
        if not period:
            result = self.recall(topic, excluded)
            if not name_query(topic):
                result = [n for n in result if not n.startswith("Caller name: ")]
            return dict(period="subject", quality="match" if result else "none", notes=result)
        available = self._available(excluded)
        rows = [r for r in available if r["kind"] == "summary"]
        if period == "resume":
            # A generic continuation should not replay dates or unrelated topics.
            thread = rows[0]["text"].split(" · ")[-1] if rows else ""
            return dict(period=period, quality="match" if thread else "none",
                        notes=[thread] if thread else [], last_thread=thread)
        if period in ("last_call", "two_calls_ago"):
            rows = rows[:1] if period == "last_call" else rows[1:2]
        elif period in ("yesterday", "last_week", "today"):
            today = now.astimezone().date()
            end = today + timedelta(days=1) if period == "today" else today
            if period == "last_week":
                end -= timedelta(days=today.weekday())
            start = end - timedelta(days=7 if period == "last_week" else 1)
            rows = [r for r in rows if start <= datetime.fromisoformat(r["created"]).astimezone().date() < end]
        quality = "match" if rows else "none"
        if topic and rows:
            rows, quality = self._rank(rows, topic, now)
        result = dict(period=period, quality=quality, notes=[self._note(r) for r in rows[:5]])
        # The Thinker sometimes routes a preference question through history.
        # Offer independently labeled facts without inventing a conversation date.
        if period == "history" and topic:
            facts = [r for r in available if r["kind"] == "fact"]
            if facts:
                matches, _ = self._rank(facts, topic, now)
                result["facts"] = [self._note(r) for r in matches[:3]]
        if rows and period in ("last_call", "two_calls_ago"):
            if features.CONTINUITY:
                # The final accepted fragment is the last known discussion,
                # never an inferred transcript or the assistant's next line.
                result["last_thread"] = rows[0]["text"].split(" · ")[-1]
            when = datetime.fromisoformat(rows[0]["created"]).astimezone()
            result["saved_date"] = f"{when:%B} {when.day}, {when.year}"
        return result

    def recall(self, query="", excluded=()):
        if query and lookup_intent(query)[0]:
            return self.lookup(query, excluded)["notes"]
        caller = self.db.execute(
            "SELECT text FROM memories WHERE kind='fact' AND topic='name' AND confirmed=1").fetchone()
        pinned = ["Caller name: " + caller["text"]] if caller else []
        if name_query(query):
            return pinned
        now = datetime.now(timezone.utc)
        available = self._available(excluded)
        if not query or query.lower().strip(" .?!") in ("all", "me", "everything", "about me"):
            latest = next((r for r in available if r["kind"] == "summary"), None)
            if latest:
                pinned.append("Latest saved " + self._note(latest))
            rows = [r for r in available if r is not latest and (r["kind"] == "fact" or r["pinned"])]
            rows.sort(key=lambda r: (r["pinned"], priority(r, now), r["updated"]), reverse=True)
        else:
            rows, _ = self._rank(available, query, now)
        return pinned + [self._note(r) for r in rows[:5-len(pinned)]]

    def _put(self, kind, topic, text, category=None, importance=.6, confidence=1., confirmed=True):
        now = datetime.now(timezone.utc).isoformat()
        category = category or ("identity" if kind == "fact" and topic == "name" else kind)
        if category != "identity" and IDENTITY.search(text):
            raise ValueError("Use Identity for caller names")
        v = self.embed((topic + ": " if kind == "fact" else "") + text).astype(np.float32).tobytes()
        key = kind, topic
        self.db.execute("""INSERT INTO memories(kind,topic,text,created,updated,vector,
            category,importance,confidence,confirmed,lastMentioned) VALUES(?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(kind,topic) DO UPDATE SET text=excluded.text,updated=excluded.updated,
            vector=excluded.vector,category=excluded.category,importance=excluded.importance,
            confidence=excluded.confidence,confirmed=excluded.confirmed,lastMentioned=excluded.updated,
            mentions=0,archived=0""", (*key, text, now, now, v, category, importance, confidence, confirmed, now))
        row = self.db.execute("SELECT * FROM memories WHERE kind=? AND topic=?", key).fetchone()
        if not row or row["text"] != text or not row["vector"] or row["updated"] != now:
            raise sqlite3.IntegrityError("Memory write verification failed")
        self.db.execute("DELETE FROM mentions WHERE memory=?", (row["id"],))
        if kind == "fact":
            self.db.execute("DELETE FROM pending WHERE topic=?", (topic,))
        return row["id"]

    def _mention(self, ident, session):
        if not self.db.execute("INSERT OR IGNORE INTO mentions VALUES(?,?)", (ident, session)).rowcount:
            return False
        result = self.db.execute("UPDATE memories SET mentions=mentions+1,lastMentioned=? WHERE id=?",
                                 (datetime.now(timezone.utc).isoformat(), ident))
        if result.rowcount != 1:
            raise sqlite3.IntegrityError("Mention verification failed")
        return True

    def change(self, action, ident, text=""):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if action == "erase" and text == "DELETE ALL":
                self.db.execute("DELETE FROM pending")
                self.db.execute("DELETE FROM memories")
                return
            if action in ("confirm", "dismiss_candidate"):
                row = self.db.execute("SELECT * FROM pending WHERE -id=?", (ident,)).fetchone()
                if not row:
                    raise ValueError("Proposal expired")
                if action == "confirm":
                    value = clean(text or row["text"], 180 if row["category"] == "identity" else 480)
                    saved = self._put("fact", row["topic"], value, row["category"], row["importance"])
                    if row["session"] and value == row["text"]:
                        self._mention(saved, row["session"])
                else:
                    self.db.execute("DELETE FROM pending WHERE id=?", (row["id"],))
                return
            row = self.db.execute("SELECT * FROM memories WHERE id=?", (ident,)).fetchone()
            if not row:
                raise ValueError("Unknown memory")
            if action == "edit":
                limit = 180 if row["category"] == "identity" else 480
                self._put(row["kind"], row["topic"], clean(text, limit), row["category"], row["importance"])
                self.deduplicate()
            elif action in ("pin", "unpin"):
                self.db.execute("UPDATE memories SET pinned=? WHERE id=?", (action == "pin", ident))
            elif action == "delete":
                self.db.execute("DELETE FROM memories WHERE id=?", (ident,))
            else:
                raise ValueError("Unknown action")

    def forget(self, query):
        if subject(clean(query).strip(" .?!")) == "name":
            with self.db:
                removed = self.db.execute("DELETE FROM pending WHERE topic='name'").rowcount
                return bool(removed + self.db.execute(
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
        # Keep the whole-turn safety boundary, including across split fields.
        if (not isinstance(data, dict) or data.get("sensitive") is not False
                or BLOCK.search(json.dumps(data, ensure_ascii=False))):
            return WriteResult()
        facts = data.get("facts", {})
        if not isinstance(facts, dict) or len(facts) > 4:
            return WriteResult()
        entries = {}
        rejected = 0
        if lookup:
            return WriteResult()
        for label, value in facts.items():
            try:
                key = subject(clean(label, 60))
                meta = value if isinstance(value, dict) else {"text": value}
                text = clean(meta.get("text"), 180)
                category = meta.get("category", "fact")
                if not key or category not in ("identity", "fact", "preference", "plan"):
                    raise ValueError()
                if key == "name" or category == "identity" or IDENTITY.search(text) or IDENTITY.search(key):
                    key, category = "name", "identity"
                importance = metric(meta.get("importance", .6))
                confidence = metric(meta.get("confidence", data.get("confidence", .85)))
                if any(pattern.search(key + " " + text) for pattern in (AFFECT, TRIVIAL)):
                    raise ValueError()
                if meta.get("explicit") is False or meta.get("durable") is False:
                    raise ValueError()
                if meta.get("uncertain") or data.get("uncertain") or re.search(
                        r"\b(maybe|might|possibly|probably|unsure|uncertain)\b", text, re.I):
                    confidence = min(.5, confidence)
                entries[key] = (text, category, importance, confidence)
            except ValueError:
                rejected += 1

        try:
            query = clean(data.get("topic"), 100)
        except ValueError:
            query = ""
        target = data.get("replaces")
        target = subject(target) if isinstance(target, str) else ""
        written = pending = reinforced = 0
        summarized = False
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            for key, (text, category, importance, confidence) in entries.items():
                correction = False
                if target and len(entries) == 1 and "name" not in (key, target):
                    if (target == key or search_words(target) & search_words(key + " " + text)):
                        correction = bool(self.db.execute(
                            "SELECT 1 FROM memories WHERE kind='fact' AND topic=?", (target,)).fetchone())
                        if correction:
                            key = target
                old = self.db.execute("SELECT * FROM memories WHERE kind='fact' AND topic=?", (key,)).fetchone()
                if not old and key != "name":
                    old = self.db.execute("""SELECT * FROM memories WHERE kind='fact' AND topic!='name'
                        AND text=? COLLATE NOCASE""", (text,)).fetchone()
                    if old:
                        key = old["topic"]
                if old and self.canonical(old["text"]) == self.canonical(text):
                    if confidence >= .8 and not old["archived"]:
                        reinforced += self._mention(old["id"], session)
                    continue
                waiting = self.db.execute("SELECT 1 FROM pending WHERE topic=? OR text=? COLLATE NOCASE",
                                          (key, text)).fetchone()
                if (waiting or category == "identity" or confidence < .8 or (target and not correction)
                        or (old and (not correction or old["confirmed"] or old["archived"]))):
                    self.db.execute("""INSERT OR IGNORE INTO pending
                        (topic,text,category,importance,confidence,updated,session) VALUES(?,?,?,?,?,?,?)""",
                        (key, text, category, importance, confidence, datetime.now(timezone.utc).isoformat(), session))
                    if not self.db.execute("SELECT 1 FROM pending WHERE topic=? AND text=?", (key,text)).fetchone():
                        raise sqlite3.IntegrityError("Proposal verification failed")
                    pending += 1
                    continue
                ident = self._put("fact", key, text, category, importance, confidence, False)
                self._mention(ident, session)
                written += 1

            # Never duplicate a proposal or a correctable fact into call history.
            # A separate discussion can coexist with an accepted fact. Reject
            # corrections, uncertainty, personal assertions and shared subjects.
            mixed = (features.CONTINUITY and facts and written and not pending and not rejected
                     and not data.get("rename") and "name" not in entries)
            if (not facts or mixed) and data.get("summary") and not data.get("uncertain") and not target:
                try:
                    summary = conversation_summary(clean(data["summary"], 160))
                    if mixed and (re.search(r"\b(?:my|their|prefers?|likes?|plans?|owns?|lives?|works?|wants?)\b", summary, re.I)
                                  or any(conversation_words(summary) & conversation_words(k + " " + v[0])
                                         for k, v in entries.items())):
                        raise ValueError()
                    if (not summary or any(p.search(summary) for p in (AFFECT, TRIVIAL, IDENTITY))
                            or metric(data.get("confidence", .85)) < .8
                            or data.get("meaningful") is False
                            or any(self.canonical(r[0]) in self.canonical(summary) for r in
                                   self.db.execute("SELECT text FROM pending UNION SELECT text FROM memories WHERE category='identity'"))):
                        raise ValueError()
                except ValueError:
                    rejected += 1
                else:
                    row = self.db.execute("SELECT text FROM memories WHERE kind='summary' AND topic=?",
                                          (session,)).fetchone()
                    parts = row[0].split(" · ") if row else []
                    if summary not in parts or (features.CONTINUITY and parts[-1] != summary):
                        if summary in parts:
                            parts.remove(summary)
                        parts.append(summary)
                        while len(" · ".join(parts)) > 480:
                            parts.pop(0)
                        self._put("summary", session, " · ".join(parts), "summary", .45, .85, False)
                        summarized = True
        return WriteResult(written, summarized, rejected, query, pending, reinforced)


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
                return None if operation == "record" else []
            if self.store is None:
                self.store = Store(self.directory)
            result = getattr(self.store, operation)(*args)
            if operation == "open":
                return result, self.store.subjects()
            return result
        return await asyncio.get_running_loop().run_in_executor(self.executor, execute)

    def close(self):
        def close_db():
            if self.store:
                self.store.db.close()
        self.executor.submit(close_db)
        self.executor.shutdown()

"""Isolated model-backed title and retrieval checks. Only synthetic inputs."""
import asyncio
from pathlib import Path
import sqlite3
import tempfile
import time

from scripts.check_memory import call, manage, server
from src.cadence.memory.memory_store import Store

TOPICS = (
    "Neanderthal migration out of Africa", "Bhagavad Gita and the nature of duty",
    "Saturn and its rings", "ocean currents in the Atlantic", "volcanoes in Iceland",
    "apples and orchard pruning", "solar energy storage", "photography in low light",
    "artificial intelligence in robotics", "trains in the Swiss Alps",
    "architecture of Roman aqueducts", "penguins in Antarctica", "jazz piano improvisation",
    "homemade bread and sourdough", "dinosaur tracks in Colorado", "space telescope mirrors",
    "early printing presses in Europe", "learning Spanish grammar", "composting autumn leaves",
    "rock climbing technique", "ancient Greek philosophy", "building a wooden kayak",
    "measuring rainfall in forests", "butterfly migration routes", "urban bicycle lanes",
    "how glaciers shape valleys", "writing short detective stories", "astronaut training for spacewalks",
    "electric guitars and amplifiers", "coral reef conservation",
)


def check():
    with tempfile.TemporaryDirectory(prefix="cadence-67-") as directory:
        store = Store(directory)
        with store.db:
            for i, topic in enumerate(TOPICS):
                store._put("summary", str(i), "Discussed " + topic + ".")
        cases = [(topic, "history", topic) for topic in TOPICS]
        cases += [(f"What did we discuss about {t}?", "today", t) for t in TOPICS[:8]]
        cases += [("all", "last_call", TOPICS[-1]), ("all", "two_calls_ago", TOPICS[-2])]
        hits = 0
        for query, period, expected in cases:
            result = store.lookup(query, period=period)
            hits += bool(result["notes"] and expected in result["notes"][0])
        print("Top result", hits, "/", len(cases), flush=True)
        store.db.close()
        with server(directory):
            manage()
            deadline = time.monotonic() + 120
            with sqlite3.connect(Path(directory) / "memory.sqlite3") as db:
                while time.monotonic() < deadline:
                    if db.execute("SELECT count(*) FROM memories WHERE title IS NULL").fetchone()[0] == 0:
                        break
                    time.sleep(.5)
            entries = manage()
            for entry in entries:
                print(entry["text"], "=>", entry.get("title"), flush=True)
            valid = sum(bool(e.get("title")) for e in entries)
            print("Valid titles", valid, "/", len(entries), flush=True)
            assert hits >= 38 and valid >= 27


def resume():
    with tempfile.TemporaryDirectory(prefix="cadence-resume-") as directory:
        store = Store(directory)
        with store.db:
            store._put("summary", "recent", "Discussed making sourdough bread. · "
                       "Open question about how Saturn's rings formed.")
        store.db.close()
        with server(directory):
            answer = asyncio.run(call("Please continue where we left off in our previous conversation."))
            assert "ring" in answer or "saturn" in answer, answer
            assert any(w in answer for w in ("moon", "ice", "debris", "rock", "gravity", "dust")), answer
            manage("erase", text="DELETE ALL")
            missing = asyncio.run(call("What did we talk about in our last call?"))
            assert not any(term in missing for term in ("saturn", "sourdough", "bread", "rings")), missing
            assert not manage()


if __name__ == "__main__":
    import sys
    if "--resume" in sys.argv:
        resume()
    else:
        check()

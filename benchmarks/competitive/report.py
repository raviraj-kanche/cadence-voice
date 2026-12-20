"""Summarize a set of comparable runs without excluding missed turns silently."""
import argparse
import json
from pathlib import Path
from statistics import median


def summarize(results):
    if len({r["caller_sha256"] for r in results}) != 1:
        raise ValueError("Use runs with the same synthetic caller")
    for r in results:
        rows = r["turns"]
        timings = [t["activity_ms"] for t in rows if t["activity_ms"] is not None]
        overlap = sum(t["overlap"] for t in rows)
        gaps = len(rows) - len(timings) - overlap
        yield (r["engine"], r["trial"], r.get("pause", "-"),
               f"{len(timings)}/{len(rows)}", overlap, gaps,
               median(timings) if timings else "-", r["sampled_peak_gib"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args()
    results = []
    for file in args.files:
        data = json.loads(file.read_text())
        results.extend(data if isinstance(data, list) else [data])
    print("engine trial pause timed overlap missing median_ms sampled_peak_GiB")
    for row in summarize(results):
        print(*row)


if __name__ == "__main__":
    main()

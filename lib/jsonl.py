"""Append-only JSONL log helpers. Never rewrite or reorder existing lines."""
import json
import os


def append(path, record):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    line = json.dumps(record, sort_keys=True)
    with open(path, "a") as f:
        f.write(line + "\n")


def read_all(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def last_matching(path, predicate):
    """Return the most recent record for which predicate(record) is True, or None."""
    result = None
    for record in read_all(path):
        if predicate(record):
            result = record
    return result

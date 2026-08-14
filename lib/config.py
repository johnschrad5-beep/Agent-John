"""Loads model/strategy config and hashes it so guardrails.json can pin a version.

The hash is over the exact bytes on disk (not the parsed dict), so any edit to
config.yaml -- whitespace included -- changes the hash and trips the pin check.
"""
import hashlib
import yaml

DEFAULT_PATH = "config.yaml"


def load(path=DEFAULT_PATH):
    with open(path) as f:
        return yaml.safe_load(f)


def content_hash(path=DEFAULT_PATH):
    with open(path, "rb") as f:
        raw = f.read()
    return hashlib.sha256(raw).hexdigest()[:12]

"""Git revision tagging for journaled records. A dirty tree means the code that
produced a record cannot be reproduced later, so callers must be able to see that."""
import subprocess


def revision():
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short=12", "HEAD"],
            stderr=subprocess.DEVNULL,
        ).decode().strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"

    dirty = subprocess.call(
        ["git", "diff", "--quiet", "--ignore-submodules", "HEAD"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) != 0
    return f"{sha}-dirty" if dirty else sha

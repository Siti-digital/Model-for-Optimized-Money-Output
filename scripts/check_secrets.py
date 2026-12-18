"""Fail if any value from .env appears in a git-tracked or staged file. Prints file names only, never values.

    python scripts/check_secrets.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    env = ROOT / ".env"
    if not env.exists():
        print("no .env present: nothing to check")
        return 0
    from dotenv import dotenv_values
    secrets = [v for k, v in dotenv_values(env).items() if v and len(v) >= 8 and k != "SEC_USER_AGENT"]
    files = subprocess.run(["git", "ls-files", "--cached"], cwd=ROOT, capture_output=True, text=True).stdout.split("\n")
    hits = []
    for f in filter(None, files):
        p = ROOT / f
        if not p.is_file() or p.name == ".env":
            continue
        data = p.read_bytes()
        if any(s.encode() in data for s in secrets):
            hits.append(f)
    if hits:
        print("SECRET VALUES FOUND IN:", *hits, sep="\n  ")
        return 1
    print(f"ok: {len(secrets)} key values checked against {len(files)} tracked files")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Compare SSH public-key type and payload without displaying either key."""

import sys
from pathlib import Path


def fields(path: Path) -> tuple[str, str]:
    parts = path.read_text(encoding="ascii").split()
    if len(parts) < 2:
        raise ValueError("not a public key")
    return parts[0], parts[1]


def main() -> int:
    if len(sys.argv) != 3:
        return 2
    try:
        return 0 if fields(Path(sys.argv[1])) == fields(Path(sys.argv[2])) else 1
    except (OSError, UnicodeError, ValueError):
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

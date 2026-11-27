#!/usr/bin/env python3
"""Canonicalize OpenSSH armor without writing key material to stdout."""

import base64
import os
import sys
import textwrap
from pathlib import Path

BEGIN = b"-----BEGIN OPENSSH PRIVATE KEY-----"
END = b"-----END OPENSSH PRIVATE KEY-----"
MAGIC = b"openssh-key-v1\0"


def main() -> int:
    if len(sys.argv) != 3:
        return 2

    source, destination = map(Path, sys.argv[1:])
    try:
        lines = source.read_bytes().splitlines()
        if len(lines) < 3 or lines[0].strip() != BEGIN or lines[-1].strip() != END:
            return 1

        blob = base64.b64decode(b"".join(line.strip() for line in lines[1:-1]), validate=True)
        if not blob.startswith(MAGIC):
            return 1

        armored = (
            BEGIN
            + b"\n"
            + b"\n".join(line.encode("ascii") for line in textwrap.wrap(base64.b64encode(blob).decode("ascii"), 70))
            + b"\n"
            + END
            + b"\n"
        )
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as output:
            output.write(armored)
        os.chmod(destination, 0o600)
        return 0
    except (OSError, ValueError, UnicodeError):
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Commands for one project's SQLite memory.

    uv run python -m app.store verify --db data/demo/run1/memory.sqlite
"""

from __future__ import annotations

import sys

from app.store.verify import main as verify_main

USAGE = "usage: python -m app.store verify --db PATH [--json]"


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print(
            f"{USAGE}\n"
            "\n"
            "verify   list task versions with no matching approve review",
            file=sys.stdout if args else sys.stderr,
        )
        return 0 if args else 2
    command, rest = args[0], args[1:]
    if command == "verify":
        return verify_main(rest)
    print(f"error: unknown command {command!r}", file=sys.stderr)
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

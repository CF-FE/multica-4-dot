"""Render a reviewed common decision trigger into one original role prompt."""

import argparse
from hashlib import sha256
from pathlib import Path
import sys


HEADING = "## 主动推进与按需决策"
SOURCE = Path(__file__).with_name("decision-trigger.txt")


def render(instructions: str, old_digest: str, new_trigger: str) -> str:
    lines = instructions.split("\n")
    headings = [index for index, line in enumerate(lines) if line == HEADING]
    if len(headings) != 1 or headings[0] + 1 >= len(lines):
        raise ValueError("Expected exactly one decision section followed by a trigger line")
    index = headings[0] + 1
    if sha256(lines[index].encode()).hexdigest() != old_digest:
        raise ValueError("Current trigger differs from the reviewed version")
    if not new_trigger.strip() or new_trigger.splitlines() != [new_trigger]:
        raise ValueError("Replacement trigger must be a nonempty single line")
    lines[index] = new_trigger
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instructions", type=Path, help="UTF-8 prompt read back from the original role")
    parser.add_argument("old_digest", help="SHA-256 of the old trigger line without the final newline")
    parser.add_argument("--source", type=Path, default=SOURCE, help="Reviewed trigger text")
    args = parser.parse_args()
    try:
        instructions = args.instructions.read_bytes().decode()
        trigger = args.source.read_bytes().decode().removesuffix("\n")
        sys.stdout.buffer.write(render(instructions, args.old_digest, trigger).encode())
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()

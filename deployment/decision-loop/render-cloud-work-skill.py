"""Insert the cloud-work routing section into an upstream Decision Service Skill."""
import argparse
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path, help="exact upstream SKILL.md bytes")
    args = parser.parse_args()
    upstream = args.upstream.read_bytes()
    overlay = Path(__file__).with_name("decision-service-routing-overlay.md").read_bytes()
    anchor = b"- `evaluate_decision` accepts"
    if upstream.count(anchor) != 1 or overlay.splitlines()[0] in upstream:
        parser.error("expected one upstream evaluate_decision section and no existing routing overlay")
    sys.stdout.buffer.write(upstream.replace(anchor, overlay.rstrip(b"\n") + b"\n\n" + anchor, 1))


if __name__ == "__main__":
    main()

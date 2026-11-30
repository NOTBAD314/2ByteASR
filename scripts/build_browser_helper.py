"""Create a deterministic ZIP and release receipts for Chrome, Edge and Brave."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from twobyteasr.app.browser_helper_release import publish_chromium


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(publish_chromium(ROOT / "assets", args.output))


if __name__ == "__main__":
    main()

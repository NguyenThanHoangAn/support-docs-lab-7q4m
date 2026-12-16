"""Run a fresh Zendesk export followed by Gemini File Search delta sync."""

import argparse
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
LOGGER = logging.getLogger(__name__)


def run_daily(store, limit, apply):
    with TemporaryDirectory(prefix="optibot-") as temporary:
        articles = Path(temporary) / "articles"
        LOGGER.info("Scraping Zendesk (limit=%s, zero means all).", limit)
        subprocess.run(
            [sys.executable, "-u", str(ROOT / "scraper.py"), "--output", str(articles), "--limit", str(limit)],
            check=True,
        )
        LOGGER.info("Starting Gemini delta sync (mode=%s).", "apply" if apply else "dry-run")
        command = [
            sys.executable, "-u", str(ROOT / "delta_gemini.py"),
            "--store", store, "--articles", str(articles),
        ]
        if apply:
            command.append("--apply")
        subprocess.run(command, check=True)
        LOGGER.info("Daily job finished successfully.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", default=os.getenv("GEMINI_STORE"), help="Gemini File Search resource name")
    parser.add_argument("--limit", type=int, default=0, help="Scraper limit, with 0 meaning all")
    parser.add_argument("--apply", action="store_true", help="Write the planned changes to Gemini")
    args = parser.parse_args()
    if not args.store or not re.fullmatch(r"fileSearchStores/[^/\s]+", args.store):
        parser.error("Set GEMINI_STORE or pass --store with the full fileSearchStores/... resource name.")
    if args.limit < 0:
        parser.error("--limit must be nonnegative")
    if not os.getenv("GEMINI_API_KEY", "").strip():
        parser.error("Set GEMINI_API_KEY before running the job.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)sZ %(levelname)s %(message)s")
    import time
    logging.Formatter.converter = time.gmtime
    try:
        run_daily(args.store, args.limit, args.apply)
    except subprocess.CalledProcessError as error:
        LOGGER.error("%s failed with exit code %s.", Path(error.cmd[2]).name, error.returncode)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

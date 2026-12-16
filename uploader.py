"""Upload the scraped Markdown articles to a new OpenAI vector store."""

import argparse
import logging
import os
from pathlib import Path

LOGGER = logging.getLogger(__name__)
DEFAULT_ARTICLES = Path(__file__).resolve().parent / "articles"
EXPECTED_FILES = 30


def collect_files(directory):
    files = sorted(path for path in directory.glob("*.md") if path.is_file())
    if len(files) != EXPECTED_FILES:
        raise ValueError(f"Expected {EXPECTED_FILES} Markdown files in {directory}, found {len(files)}.")
    for path in files:
        if not path.read_text(encoding="utf-8-sig").strip():
            raise ValueError(f"Empty Markdown file: {path}")
    return files


def upload(client, files, name):
    store = client.vector_stores.create(name=name)
    LOGGER.info("Vector Store ID: %s", store.id)
    batch = client.vector_stores.file_batches.upload_and_poll(
        vector_store_id=store.id,
        files=files,
    )
    counts = batch.file_counts
    LOGGER.info(
        "Batch %s (%s): total=%s completed=%s failed=%s cancelled=%s in_progress=%s",
        batch.id, batch.status, counts.total, counts.completed,
        counts.failed, counts.cancelled, counts.in_progress,
    )
    LOGGER.info("Chunking: auto (800 tokens maximum, 400 overlap per OpenAI docs).")
    LOGGER.info("The batch API does not report the number of indexed chunks.")
    return (
        batch.status == "completed"
        and counts.total == counts.completed == len(files)
        and not (counts.failed or counts.cancelled or counts.in_progress)
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--articles", type=Path, default=DEFAULT_ARTICLES)
    parser.add_argument("--name", default="OptiBot Support Docs")
    parser.add_argument("--dry-run", action="store_true", help="Validate local files without calling the API.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        files = collect_files(args.articles)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Input error: {error}\n")

    LOGGER.info("Found %s nonempty Markdown files in %s", len(files), args.articles)
    if args.dry_run:
        return
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        parser.exit(1, "Set OPENAI_API_KEY before uploading.\n")

    try:
        from openai import OpenAI, OpenAIError
    except ImportError:
        parser.exit(1, "Install the SDK: python -m pip install -r requirements.txt\n")

    try:
        with OpenAI() as client:
            complete = upload(client, files, args.name)
    except OpenAIError as error:
        status = getattr(error, "status_code", None)
        detail = f" (HTTP {status})" if status is not None else ""
        request_id = getattr(error, "request_id", None)
        reference = f" Request ID: {request_id}." if request_id else ""
        parser.exit(1, f"OpenAI API error: {type(error).__name__}{detail}.{reference}\n")
    if not complete:
        parser.exit(1, "Upload incomplete. Check the batch and Vector Store IDs above.\n")


if __name__ == "__main__":
    main()

"""Upload the 30 scraped articles to a new Gemini File Search store."""

import argparse
import logging
import os
import time
from pathlib import Path

from uploader import DEFAULT_ARTICLES, collect_files

LOGGER = logging.getLogger(__name__)
CHUNK_SIZE = 400
CHUNK_OVERLAP = 80
POLL_INTERVAL_SECONDS = 2
POLL_TIMEOUT_SECONDS = 300


def wait_for_index(client, operation):
    deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
    while not operation.done:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"Indexing still pending for {operation.name}. Check the store before retrying.")
        time.sleep(min(POLL_INTERVAL_SECONDS, remaining))
        operation = client.operations.get(operation)
    if operation.error:
        code = operation.error.get("code", "unknown")
        raise RuntimeError(f"Gemini indexing failed (code {code}, operation {operation.name}).")
    return operation


def upload(client, files, name):
    store = client.file_search_stores.create(config={"display_name": name})
    LOGGER.info("Gemini File Search store: %s", store.name)
    LOGGER.info("Chunking: up to %s tokens, up to %s overlapping tokens.", CHUNK_SIZE, CHUNK_OVERLAP)
    completed = 0

    try:
        for path in files:
            LOGGER.info("Uploading %s (%s/%s)", path.name, completed + 1, len(files))
            operation = client.file_search_stores.upload_to_file_search_store(
                file=path,
                file_search_store_name=store.name,
                config={
                    "display_name": path.name,
                    "mime_type": "text/plain",
                    "chunking_config": {
                        "white_space_config": {
                            "max_tokens_per_chunk": CHUNK_SIZE,
                            "max_overlap_tokens": CHUNK_OVERLAP,
                        },
                    },
                },
            )
            wait_for_index(client, operation)
            completed += 1
            LOGGER.info("Indexed %s", path.name)
    finally:
        LOGGER.info("Indexed files: %s/%s. Store: %s", completed, len(files), store.name)
        LOGGER.info("The upload operation does not report the total number of indexed chunks.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--articles", type=Path, default=DEFAULT_ARTICLES)
    parser.add_argument("--name", default="OptiBot Support Docs")
    parser.add_argument("--dry-run", action="store_true", help="Validate Markdown files without calling Gemini.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        files = collect_files(args.articles)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Input error: {error}\n")

    LOGGER.info("Found %s nonempty Markdown files in %s", len(files), args.articles)
    if args.dry_run:
        return

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        parser.exit(1, "Set GEMINI_API_KEY before uploading.\n")

    try:
        from google import genai
        from google.genai import errors
    except ImportError:
        parser.exit(1, "Install the SDK: python -m pip install -r requirements-gemini.txt\n")

    try:
        with genai.Client(api_key=api_key, vertexai=False, http_options={"timeout": 60_000}) as client:
            upload(client, files, args.name)
    except errors.APIError as error:
        parser.exit(1, f"Gemini API error: {error.code} {error.status or ''}\n")
    except (OSError, RuntimeError) as error:
        parser.exit(1, f"Upload stopped: {error}\n")


if __name__ == "__main__":
    main()

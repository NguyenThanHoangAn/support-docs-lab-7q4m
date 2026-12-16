"""Preview or apply content changes to the existing OptiBot File Search store."""

import argparse
import hashlib
import io
import json
import logging
import os
import re
from collections import defaultdict
from pathlib import Path

from uploader_gemini import CHUNK_OVERLAP, CHUNK_SIZE, wait_for_index

ROOT = Path(__file__).resolve().parent
BASELINE = ROOT / "gemini_baseline.json"
HASH_KEY = "optibot_sha256"
ACTIVE = "STATE_ACTIVE"
FAILED = "STATE_FAILED"
LOGGER = logging.getLogger(__name__)


def sha256(data):
    """Hash Markdown identically on Windows and Linux."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def local_articles(directory):
    articles = {}
    for path in sorted(directory.glob("*.md")):
        if not re.fullmatch(r"[0-9]+\.md", path.name):
            raise ValueError(f"Expected filename <article_id>.md: {path.name}")
        data = path.read_bytes()
        header = data.decode("utf-8-sig").splitlines()[:5]
        if len(header) < 5 or header[2] != f"Article ID: {path.stem}" or not header[4].startswith("Article URL: https://support.optisigns.com/"):
            raise ValueError(f"Invalid article header: {path.name}")
        articles[path.name] = (path, sha256(data))
    if not articles:
        raise ValueError(f"No Markdown articles in {directory}")
    return articles


def indexed_hash(document):
    return next(
        (entry.string_value for entry in document.custom_metadata or [] if entry.key == HASH_KEY),
        None,
    )


def plan_changes(documents, articles, baseline):
    by_filename = defaultdict(list)
    for document in documents:
        if document.display_name in articles:
            by_filename[document.display_name].append(document)

    for filename, (path, digest) in articles.items():
        existing = by_filename[filename]
        legacy = [doc for doc in existing if not indexed_hash(doc)]
        if (
            any(not doc.name or doc.state not in {ACTIVE, FAILED} for doc in existing)
            or (legacy and (len(legacy) != 1 or filename not in baseline))
        ):
            yield "blocked", path, digest, []
            continue

        matching = [
            doc for doc in existing
            if doc.state == ACTIVE and (indexed_hash(doc) or baseline.get(filename)) == digest
        ]
        if matching:
            stale = [doc for doc in existing if doc.name != matching[0].name]
            yield ("cleanup" if stale else "skipped"), path, digest, stale
        elif existing:
            yield "updated", path, digest, existing
        else:
            yield "added", path, digest, []


def upload_version(client, store, path, digest):
    data = path.read_bytes()
    if sha256(data) != digest:
        raise ValueError(f"{path.name} changed after planning. Run again to refresh the plan.")
    with io.BytesIO(data) as file:
        operation = client.file_search_stores.upload_to_file_search_store(
            file=file,
            file_search_store_name=store,
            config={
                "display_name": path.name,
                "mime_type": "text/plain",
                "custom_metadata": [{"key": HASH_KEY, "string_value": digest}],
                "chunking_config": {"white_space_config": {
                    "max_tokens_per_chunk": CHUNK_SIZE,
                    "max_overlap_tokens": CHUNK_OVERLAP,
                }},
            },
        )
        operation = wait_for_index(client, operation)
    name = getattr(operation.response, "document_name", None)
    if not name or not name.startswith(store + "/documents/"):
        raise RuntimeError(f"No indexed document ID returned for {path.name}.")
    document = client.file_search_stores.documents.get(name=name)
    if document.state != ACTIVE or indexed_hash(document) != digest:
        raise RuntimeError(f"New version of {path.name} is not verified active. Old version kept.")


def sync(client, store, articles, baseline, apply):
    documents = client.file_search_stores.documents
    plan = list(plan_changes(documents.list(parent=store), articles, baseline))
    counts = dict.fromkeys(("added", "updated", "skipped", "cleanup", "blocked"), 0)
    for action, path, _, _ in plan:
        counts[action] += 1
        if action != "skipped":
            LOGGER.info("%s %s", action, path.name)
    LOGGER.info("%s %s", "PLAN" if apply else "DRY RUN", " ".join(f"{k}={v}" for k, v in counts.items()))
    if not apply:
        return
    if counts["blocked"]:
        raise RuntimeError("Resolve pending or ambiguous documents before applying. No changes made.")
    for _, _, _, stale in plan:
        if any(not doc.name.startswith(store + "/documents/") for doc in stale):
            raise RuntimeError("Unexpected document resource in the plan. No changes made.")

    completed = dict.fromkeys(counts, 0)
    try:
        for action, path, digest, stale in plan:
            if action in {"added", "updated"}:
                upload_version(client, store, path, digest)
            # A verified matching version exists before removing any stale one.
            for old in stale:
                documents.delete(name=old.name, config={"force": True})
            completed[action] += 1
            if action != "skipped":
                LOGGER.info("Applied %s %s", action, path.name)
    finally:
        LOGGER.info("APPLIED %s", " ".join(f"{k}={v}" for k, v in completed.items()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True)
    parser.add_argument("--articles", type=Path, default=ROOT / "articles")
    parser.add_argument("--apply", action="store_true", help="Upload changed files and remove replaced versions")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not re.fullmatch(r"fileSearchStores/[^/\s]+", args.store):
        parser.error("--store must be the full resource name: fileSearchStores/...")
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        parser.exit(1, "Set GEMINI_API_KEY to list the existing store documents.\n")

    from google import genai
    from google.genai import errors

    try:
        initial = json.loads(BASELINE.read_text(encoding="utf-8"))
        baseline = initial["files"] if initial["store"] == args.store else {}
        articles = local_articles(args.articles)
        with genai.Client(api_key=api_key, vertexai=False, http_options={"timeout": 60_000}) as client:
            sync(client, args.store, articles, baseline, args.apply)
    except errors.APIError as error:
        parser.exit(1, f"Gemini API error: {error.code} {error.status or ''}\n")
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"Delta update stopped: {error}\n")


if __name__ == "__main__":
    main()

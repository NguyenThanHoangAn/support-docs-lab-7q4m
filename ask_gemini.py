"""Ask OptiBot a demo question using an existing Gemini File Search store."""

import argparse
import os
import re
from urllib.parse import urlsplit

from uploader import DEFAULT_ARTICLES, collect_files

QUESTION = "How do I add a YouTube video?"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
SYSTEM_PROMPT = """You are OptiBot, the customer-support bot for OptiSigns.com.

• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply."""


def source_urls_by_file():
    sources = {}
    for path in collect_files(DEFAULT_ARTICLES):
        text = path.read_text(encoding="utf-8-sig")
        match = re.match(r"# [^\n]+\n\nArticle ID: \d+\n\nArticle URL: (\S+)", text)
        if match is None:
            raise ValueError(f"Missing article metadata in {path.name}")
        url = match.group(1)
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc != "support.optisigns.com":
            raise ValueError(f"Unexpected source URL in {path.name}")
        sources[path.name] = url
    return sources


def extract_answer(interaction, sources):
    answer_parts = []
    urls = []
    for step in interaction.steps or []:
        if step.type != "model_output":
            continue
        for block in step.content or []:
            if block.type != "text" or not block.text:
                continue
            answer_parts.append(block.text)
            for annotation in block.annotations or []:
                if annotation.type != "file_citation":
                    continue
                filename = (annotation.file_name or "").rsplit("/", 1)[-1]
                url = sources.get(filename)
                if url and url not in urls:
                    urls.append(url)
    answer = "\n".join(answer_parts).strip()
    if not answer:
        raise ValueError("Gemini returned no answer text.")
    if not urls:
        raise ValueError("Gemini returned no citations matching the local Markdown filenames.")
    return answer, urls[:3]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--store", help="Full resource name, e.g. fileSearchStores/your-store")
    mode.add_argument("--list-stores", action="store_true", help="List File Search stores for the API key")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Gemini model that supports File Search")
    parser.add_argument("--timeout", type=int, default=180, help="Query timeout in seconds (default: 180)")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.store and not re.fullmatch(r"fileSearchStores/[^/\s]+", args.store):
        parser.error("--store must be a full Gemini resource name: fileSearchStores/...")
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        parser.exit(1, "Set GEMINI_API_KEY before asking Gemini.\n")
    try:
        import httpx
        from google import genai
        from google.genai import errors
    except ImportError:
        parser.exit(1, "Install the SDK: python -m pip install -r requirements-gemini.txt\n")

    try:
        with genai.Client(api_key=api_key, vertexai=False, http_options={"timeout": 60_000}) as client:
            if args.list_stores:
                stores = list(client.file_search_stores.list())
                for store in stores:
                    print(f"{store.name}\t{store.display_name or ''}")
                if not stores:
                    print("No File Search stores found for this API key.")
                return
            sources = source_urls_by_file()
            interaction = client.interactions.create(
                model=args.model,
                timeout=args.timeout,
                input=QUESTION,
                system_instruction=SYSTEM_PROMPT,
                tools=[{"type": "file_search", "file_search_store_names": [args.store]}],
            )
        answer, urls = extract_answer(interaction, sources)
    except errors.APIError as error:
        parser.exit(1, f"Gemini API error: {error.code} {error.status or ''}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Could not verify a sourced answer: {error}\n")

    except Exception as error:
        # The interactions SDK can wrap HTTPX timeouts in a separate exception type.
        cause = error
        while cause is not None:
            if isinstance(cause, (TimeoutError, httpx.TimeoutException)):
                parser.exit(1, f"Gemini timed out after {args.timeout} seconds. Try again or raise --timeout.\n")
            cause = cause.__cause__
        raise

    print(f"Question: {QUESTION}\n\n{answer}\n\nSources:")
    for url in urls:
        print(f"- {url}")


if __name__ == "__main__":
    main()

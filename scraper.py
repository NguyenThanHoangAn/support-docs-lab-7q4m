"""Export public English OptiSigns Help Center articles to Markdown."""

import argparse
import json
from itertools import chain
import logging
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup
from markdownify import markdownify

API_BASE = "https://support.optisigns.com/api/v2/help_center/en-us/"
PRIORITY_IDS = (360051014713, 360016374813, 28295104605843, 360016981853)
TRANSIENT_STATUS = {429, 500, 502, 503, 504}
LOGGER = logging.getLogger(__name__)


def fetch_json(url):
    request = Request(url, headers={"Accept": "application/json"})
    for attempt in range(4):
        try:
            with urlopen(request, timeout=30) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code not in TRANSIENT_STATUS or attempt == 3:
                raise
            retry_after = error.headers.get("Retry-After", "")
            delay = int(retry_after) if retry_after.isdecimal() else 2 ** attempt
        except (URLError, TimeoutError):
            if attempt == 3:
                raise
            delay = 2 ** attempt
        LOGGER.warning("Request failed. Retrying in %s seconds: %s", delay, url)
        time.sleep(delay)


def list_articles():
    url = API_BASE + "articles.json?" + urlencode({"page[size]": 20})
    visited = set()
    while url:
        if url in visited:
            raise ValueError("Zendesk returned a repeated pagination URL")
        visited.add(url)
        page = fetch_json(url)
        yield from page["articles"]
        pagination = page.get("meta")
        if pagination is not None:
            if not pagination["has_more"]:
                return
            next_url = page["links"]["next"]
            if not next_url:
                raise ValueError("Zendesk reports more articles without a next link")
        else:
            next_url = page["next_page"]
        url = urljoin(url, next_url) if next_url else None
        if url and not url.startswith(API_BASE):
            raise ValueError("Zendesk returned an unexpected pagination URL")


def priority_articles():
    for article_id in PRIORITY_IDS:
        try:
            yield fetch_json(f"{API_BASE}articles/{article_id}.json")["article"]
        except HTTPError as error:
            if error.code not in {403, 404, 410}:
                raise
            LOGGER.warning("Priority article %s unavailable (HTTP %s)", article_id, error.code)


def to_markdown(article):
    soup = BeautifulSoup(article.get("body") or "", "html.parser")
    for tag in soup.select("script, style, nav, footer, iframe, .ads"):
        tag.decompose()

    source_url = article["html_url"]
    for tag in soup.select("a[href], img[src]"):
        attribute = "href" if tag.name == "a" else "src"
        target = tag[attribute].strip()
        if target and not target.startswith("#") and not urlsplit(target).scheme:
            tag[attribute] = urljoin(source_url, target)

    body = markdownify(str(soup), heading_style="ATX").strip()
    if not body:
        return None
    title = " ".join(article["title"].split())
    return (
        f"# {title}\n\n"
        f"Article ID: {article['id']}\n\n"
        f"Article URL: {source_url}\n\n"
        f"{body}\n"
    )


def export_articles(output_dir, limit):
    saved = set()
    output_dir.mkdir(parents=True, exist_ok=True)
    for article in chain(priority_articles(), list_articles()):
        article_id = int(article["id"])
        if article_id in saved or article.get("draft"):
            continue
        content = to_markdown(article)
        if content is None:
            LOGGER.warning("Skipping empty article %s", article_id)
            continue
        path = output_dir / f"{article_id}.md"
        path.write_text(content, encoding="utf-8")
        saved.add(article_id)
        LOGGER.info("Saved %s", path.name)
        if limit and len(saved) >= limit:
            break

    LOGGER.info("Saved %s unique articles in %s", len(saved), output_dir)
    minimum = limit or 30
    if len(saved) < minimum:
        raise ValueError(f"Expected at least {minimum} articles, got {len(saved)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("articles"))
    parser.add_argument("--limit", type=int, default=30, help="Maximum articles (0 exports all)")
    args = parser.parse_args()
    if args.limit < 0:
        parser.error("--limit must be nonnegative")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        export_articles(args.output, args.limit)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Export failed: {error}\n")


if __name__ == "__main__":
    main()

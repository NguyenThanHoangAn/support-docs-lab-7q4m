import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import ask_gemini
import delta_gemini
import scraper

STORE = "fileSearchStores/test"
ARTICLE = Path("360051014713.md")
URL = "https://support.optisigns.com/hc/en-us/articles/360051014713"


class ScraperTests(unittest.TestCase):
    def test_pagination_follows_next_link(self):
        next_page = scraper.API_BASE + "articles.json?page%5Bafter%5D=cursor"
        pages = [
            {"articles": [{"id": 1}], "meta": {"has_more": True}, "links": {"next": next_page}},
            {"articles": [{"id": 2}], "meta": {"has_more": False}},
        ]
        with patch.object(scraper, "fetch_json", side_effect=pages) as fetch:
            self.assertEqual([article["id"] for article in scraper.list_articles()], [1, 2])
        self.assertEqual(fetch.call_args.args, (next_page,))

    def test_markdown_keeps_metadata_and_removes_navigation(self):
        result = scraper.to_markdown({
            "id": 360051014713,
            "title": "YouTube guide",
            "html_url": URL,
            "body": '<nav>Unwanted menu</nav><h2>Setup</h2><p><a href="../123">See also</a></p>',
        })
        self.assertIn("# YouTube guide\n\nArticle ID: 360051014713\n\nArticle URL: " + URL, result)
        self.assertIn("## Setup", result)
        self.assertIn("[See also](https://support.optisigns.com/hc/en-us/123)", result)
        self.assertNotIn("Unwanted menu", result)

    def test_empty_article_is_skipped(self):
        self.assertIsNone(scraper.to_markdown({"body": "<nav>Menu only</nav>", "html_url": URL}))


def remote_article(digest):
    return SimpleNamespace(
        name=STORE + "/documents/current",
        display_name=ARTICLE.name,
        state=delta_gemini.ACTIVE,
        custom_metadata=[SimpleNamespace(key=delta_gemini.HASH_KEY, string_value=digest)],
    )


class DeltaTests(unittest.TestCase):
    def setUp(self):
        self.digest = delta_gemini.sha256(b"Current article\n")
        self.articles = {ARTICLE.name: (ARTICLE, self.digest)}

    def test_windows_and_linux_line_endings_hash_identically(self):
        self.assertEqual(delta_gemini.sha256(b"Current article\r\n"), self.digest)
        self.assertNotEqual(delta_gemini.sha256(b"New content\n"), self.digest)

    def test_plan_distinguishes_new_unchanged_and_updated_articles(self):
        cases = [
            ("added", []),
            ("skipped", [remote_article(self.digest)]),
            ("updated", [remote_article("old-hash")]),
        ]
        for expected, documents in cases:
            with self.subTest(expected=expected):
                plan = list(delta_gemini.plan_changes(documents, self.articles, {}))
                self.assertEqual([item[0] for item in plan], [expected])

    def test_dry_run_does_not_upload_or_delete(self):
        client = Mock()
        documents = client.file_search_stores.documents
        documents.list.return_value = [remote_article("old-hash")]
        with patch.object(delta_gemini, "upload_version") as upload:
            delta_gemini.sync(client, STORE, self.articles, {}, apply=False)
        upload.assert_not_called()
        documents.delete.assert_not_called()

    def test_failed_upload_preserves_the_old_version(self):
        client = Mock()
        documents = client.file_search_stores.documents
        documents.list.return_value = [remote_article("old-hash")]
        with patch.object(delta_gemini, "upload_version", side_effect=RuntimeError("Indexing failed")):
            with self.assertRaisesRegex(RuntimeError, "Indexing failed"):
                delta_gemini.sync(client, STORE, self.articles, {}, apply=True)
        documents.delete.assert_not_called()


class ChatbotTests(unittest.TestCase):
    def test_citations_resolve_to_source_url_and_deduplicate(self):
        citation = SimpleNamespace(type="file_citation", file_name=ARTICLE.name)
        block = SimpleNamespace(type="text", text="Select the YouTube app.", annotations=[citation, citation])
        response = SimpleNamespace(steps=[SimpleNamespace(type="model_output", content=[block])])
        answer, sources = ask_gemini.extract_answer(response, {ARTICLE.name: URL})
        self.assertEqual(answer, "Select the YouTube app.")
        self.assertEqual(sources, [URL])


if __name__ == "__main__":
    unittest.main()

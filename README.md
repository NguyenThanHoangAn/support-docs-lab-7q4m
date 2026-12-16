# OptiBot Mini-Clone

OptiBot answers OptiSigns support questions from public Zendesk articles. The scraper saves one Markdown file per article with its ID and canonical URL. Gemini File Search indexes the files, and Gemini 3.5 Flash-Lite answers with links verified against the cited Markdown files.

## Run locally

Use Python 3.12 and a Gemini API key. Run from the repository root in PowerShell.

```powershell
python -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements-daily.txt
$key = Read-Host 'Gemini API key' -AsSecureString
$env:GEMINI_API_KEY = [Net.NetworkCredential]::new('', $key).Password
& $py scraper.py --limit 30
& $py uploader_gemini.py
$env:GEMINI_STORE = Read-Host 'Paste the fileSearchStores/... name'
& $py ask_gemini.py --store $env:GEMINI_STORE
& $py daily_job.py --limit 30
```

The uploader creates a demo store. If you already have one, skip the upload and enter its existing name. The last command previews the delta without modifying the store.

Run the offline tests with `& $py -B -m unittest discover -s tests -v`.

## Chunking and daily sync

Chunks are capped at **400 tokens** with up to **80 tokens of overlap**. The short windows keep retrieval focused on specific instructions, while the overlap preserves context across split steps. Sync compares SHA-256 hashes after normalizing line endings. It uploads new or changed articles, verifies replacements are indexed, then removes the superseded versions.

[GitHub Actions](https://github.com/NguyenThanHoangAn/support-docs-lab-7q4m/actions/workflows/daily-sync.yml) runs the Docker job daily at **19:17 UTC / 02:17 ICT**. Set the `GEMINI_API_KEY` secret and the `GEMINI_STORE` variable. `DAILY_SYNC_APPLY=true` enables full-catalog updates on schedule. [Apply log · 10 added](https://github.com/NguyenThanHoangAn/support-docs-lab-7q4m/actions/runs/49791293963) · [Repeat log · 40 skipped](https://github.com/NguyenThanHoangAn/support-docs-lab-7q4m/actions/runs/49791958646). Download `optibot-daily.log` from **Artifacts**.

## Demo

<img src="screenshots/assistant-demo.png" alt="Google AI Studio Preview showing the YouTube question, answer, and OptiSigns source URL" width="640">

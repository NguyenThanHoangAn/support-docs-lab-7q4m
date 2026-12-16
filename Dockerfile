FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY requirements-daily.txt requirements-gemini.txt ./
RUN python -m pip install --no-cache-dir -r requirements-daily.txt
COPY daily_job.py scraper.py delta_gemini.py uploader_gemini.py uploader.py gemini_baseline.json ./

USER 65532:65532
ENTRYPOINT ["python", "daily_job.py"]

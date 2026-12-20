# Fake Google People API (and, later, Immich) for the E2E stack only.
# Pinned so the image does not change under us between CI runs; Dependabot
# (package-ecosystem: docker and pip for this directory) bumps it.
FROM python:3.14.10-slim

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir --only-binary :all: -r requirements.txt

COPY app.py ./

USER nobody

EXPOSE 8000

HEALTHCHECK --interval=5s --timeout=3s --start-period=5s --retries=12 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]

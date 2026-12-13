FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN groupadd --system app \
    && useradd --system --gid app --home-dir /app --shell /usr/sbin/nologin app

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY ingest.py download_gfs.py tile_server.py index.html ./
COPY scripts ./scripts
COPY data_handlers ./data_handlers
COPY static ./static

RUN mkdir -p /app/data/raw /app/data/preprocessed /app/data/staging \
    && chown -R app:app /app

USER app

EXPOSE 8000

CMD ["uvicorn", "tile_server:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]

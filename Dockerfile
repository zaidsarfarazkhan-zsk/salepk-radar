FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SALEPK_DB_PATH=/data/salepk.db \
    SALEPK_SYNC_INTERVAL_MINUTES=60

WORKDIR /app
COPY config.py db.py scraper.py seed_data.py server.py ./
COPY static ./static

RUN mkdir -p /data && useradd -m -u 1000 appuser && chown -R appuser:appuser /app /data
USER appuser

VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import os, urllib.request; p=os.environ.get('PORT','8080'); urllib.request.urlopen(f'http://127.0.0.1:{p}/api/health', timeout=3)" || exit 1

CMD ["sh", "-c", "python3 server.py --host 0.0.0.0 --port ${PORT:-8080} --interval ${SALEPK_SYNC_INTERVAL_MINUTES:-60}"]

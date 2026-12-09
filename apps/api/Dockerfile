FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN useradd --system --uid 10001 rvcc
COPY pyproject.toml ./
COPY rvcc ./rvcc
RUN pip install --no-cache-dir .
COPY alembic.ini ./
COPY migrations ./migrations
USER rvcc
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1
# Migrations run on every start, then a single worker (the module registry and event
# dispatcher live in-process; one worker is plenty for a household).
CMD ["sh", "-c", "alembic upgrade head && uvicorn rvcc.asgi:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips='*'"]

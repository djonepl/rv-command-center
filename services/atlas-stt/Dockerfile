FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    MALLOC_ARENA_MAX=2 \
    HF_HOME=/tmp/hf HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_XET=1
WORKDIR /app
RUN useradd --system --uid 10011 --user-group atlas-stt
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py ./
USER 10011:10011
EXPOSE 8767
# Only used if the container is started without compose.yaml, which has its own.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15m \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8767/health', timeout=4)"]
CMD ["python", "server.py"]

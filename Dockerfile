FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    FDB_HOME=/data

WORKDIR /app

COPY pyproject.toml README.md LICENSE policy.md fuck_data_brokers.py fdb_ui.py launch-ui.sh ./
COPY src/ ./src/
COPY ui/ ./ui/

RUN mkdir -p /data && chmod +x /app/fdb_ui.py /app/launch-ui.sh

VOLUME ["/data"]
EXPOSE 8742

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8742/api/meta', timeout=3)" || exit 1

CMD ["python3", "fdb_ui.py", "--host", "0.0.0.0", "--port", "8742", "--no-browser"]

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY lantern ./lantern
RUN pip install --no-cache-dir . && useradd --uid 10001 --create-home lantern && mkdir /data && chown lantern:lantern /data
USER lantern
VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3)"
CMD ["python", "-m", "lantern.server", "--db", "/data/lantern.db", "--host", "0.0.0.0", "--workers", "0"]

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DEALIT_HOST=0.0.0.0 DEALIT_PORT=8787
WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --uid 10001 dealit
COPY app.py ./app.py
COPY templates ./templates
COPY static ./static
COPY data/sample_catalog.json ./data/sample_catalog.json
RUN mkdir -p /app/data /app/persist && chown -R dealit:dealit /app
USER 10001
EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=4s --start-period=10s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/api/health', timeout=2).read()" || exit 1
CMD ["python", "app.py"]

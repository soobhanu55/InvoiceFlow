# The public demo API. Build from the repository root: docker build -f deploy/Dockerfile .
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr poppler-utils && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements-live.txt .
RUN pip install --no-cache-dir -r requirements-live.txt
COPY agent/ agent/
COPY mcp_server/ mcp_server/
COPY samples/ samples/
RUN useradd -u 10001 app && mkdir data && chown app data
USER 10001
EXPOSE 8000
CMD ["uvicorn", "agent.live:app", "--host", "0.0.0.0", "--port", "8000"]

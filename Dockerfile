FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

COPY pyproject.toml config.v4.json ./
COPY src/ ./src/
COPY knowledge_base/ ./knowledge_base/
COPY docs/ml-evaluation.json ./docs/ml-evaluation.json
COPY artifacts/ml/future-test-current.json ./artifacts/ml/future-test-current.json

RUN pip install --no-cache-dir "psycopg[binary]>=3.2" "sqlglot>=30.27" "numpy>=2.5" "scipy>=1.18" "tzdata>=2025.2"

EXPOSE 8765
CMD ["python", "-m", "retail_app.server"]

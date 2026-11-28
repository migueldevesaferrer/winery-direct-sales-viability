FROM python:3.13.14-slim

WORKDIR /app
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    MLFLOW_DISABLE_AGENT_HINT=1

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && python -m pip install --no-cache-dir uv==0.13.7

COPY pyproject.toml uv.lock README.md LICENSE ./
COPY winery_direct_sales_viability ./winery_direct_sales_viability
RUN uv sync --locked --no-dev

COPY tests ./tests
COPY data/sample ./data/sample

EXPOSE 5000
CMD ["mlflow", "server", "--host", "0.0.0.0", "--port", "5000", "--backend-store-uri", "sqlite:////app/data/mlflow/mlflow.db", "--no-serve-artifacts", "--default-artifact-root", "file:///app/data/mlflow/artefactos"]

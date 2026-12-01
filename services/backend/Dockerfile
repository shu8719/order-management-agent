# api と worker の共通イメージ（起動コマンドだけ変えて2つの Cloud Run サービスに置く）。
#   api:    uvicorn --factory juhacchu.main:api_app    （既定の CMD）
#   worker: uvicorn --factory juhacchu.main:worker_app （deploy.sh が --args で上書き）
FROM ghcr.io/astral-sh/uv:0.13.3 AS uv

FROM python:3.13-slim
COPY --from=uv /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH=/app/.venv/bin:$PATH

WORKDIR /app
# 依存だけ先に入れて、ソースの変更でキャッシュが切れないようにする
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev

RUN useradd --system --uid 10001 app
USER app

EXPOSE 8080
CMD ["uvicorn", "--factory", "juhacchu.main:api_app", "--host", "0.0.0.0", "--port", "8080"]

# syntax=docker/dockerfile:1

FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Build the venv at its runtime path: console scripts hard-code their interpreter path.
# Dependencies go first so source edits don't bust the dependency layer.
COPY pyproject.toml uv.lock ./
COPY packages/synitree-sdk/pyproject.toml packages/synitree-sdk/README.md packages/synitree-sdk/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-workspace
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

FROM python:3.14-slim-bookworm AS runtime
ARG SYNITREE_BUILD_COMMIT=dev
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SYNITREE_BUILD_COMMIT=${SYNITREE_BUILD_COMMIT}
RUN groupadd --system synitree && useradd --system --gid synitree --no-create-home synitree
WORKDIR /app
COPY --from=build --chown=synitree:synitree /app/.venv /app/.venv
USER synitree
EXPOSE 8080 9090
ENTRYPOINT ["synitree"]
CMD ["serve"]

FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
COPY --from=uv /uv /bin/uv
ENV UV_PYTHON_DOWNLOADS=0 \
    UV_PYTHON=/usr/local/bin/python3.12 \
    UV_PROJECT_ENVIRONMENT=/opt/mcplain-api \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
COPY engine/pyproject.toml engine/uv.lock engine/.python-version /src/engine/
COPY engine/src /src/engine/src
COPY api/pyproject.toml api/uv.lock api/.python-version /src/api/
WORKDIR /src/api
RUN uv sync --frozen --no-dev --no-editable --no-install-project
COPY api/src /src/api/src
RUN uv sync --frozen --no-dev --no-editable \
    && /opt/mcplain-api/bin/python -m mcplain_api.source_tree /src > /src/source-tree.txt

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN groupadd --system --gid 10002 mcplain \
    && useradd --system --uid 10002 --gid 10002 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin mcplain
COPY --from=build /opt/mcplain-api /opt/mcplain-api
COPY --from=build /src/source-tree.txt /app/source-tree.txt
COPY api/alembic.ini /app/alembic.ini
COPY api/migrations /app/migrations
WORKDIR /app
ENV PATH=/opt/mcplain-api/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER 10002:10002
EXPOSE 8000
CMD ["mcplain-api"]

FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 RECIPEINK_DATA=/data RECIPEINK_VAULT_DIR=/keys
WORKDIR /srv/recipeink
COPY requirements.txt ./
RUN --mount=type=secret,id=pip_ca if [ -f /run/secrets/pip_ca ]; then export PIP_CERT=/run/secrets/pip_ca; fi && python -m pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
RUN mkdir /data /keys && chown 10001:10001 /data /keys && chmod 700 /keys
LABEL org.opencontainers.image.licenses="MIT"
COPY --chmod=0644 LICENSE NOTICE.md docs/runtime-licenses.txt /usr/share/doc/recipeink/
COPY --chown=10001:10001 app ./app
# SQLite may spill multi-page statement journals when restoring larger databases.
# Bound per-process glibc arena retention under concurrent read/render jobs.
# Docker/Compose can override this value at runtime (0 restores glibc defaults).
ENV SQLITE_TMPDIR=/data MALLOC_ARENA_MAX=2
USER 10001:10001
EXPOSE 8100
HEALTHCHECK --interval=30s --timeout=3s --start-period=8s --retries=3 CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/healthz', timeout=2).read()"]
CMD ["python", "-m", "uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8100", "--workers", "1", "--no-access-log", "--no-proxy-headers"]

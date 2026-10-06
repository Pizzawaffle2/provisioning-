# MiSOC Provisioning application image.
#
#   podman build -t misoc-provisioning -f Containerfile .
#
# Runs Gunicorn as an unprivileged user on port 8000. Configuration is
# environment variables (see .env.example); the lifecycle workbook and
# the execution-record directory are mounted at runtime, never baked in.

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --system misoc && useradd --system --gid misoc --home /app misoc

WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY app ./app
COPY config/__init__.py config/settings.py ./config/
COPY wsgi.py ./

# Default mount points. The workbook is read-only; records persist.
RUN mkdir -p /app/config /data/executions && chown -R misoc:misoc /data
VOLUME ["/data/executions"]

ENV MATRIX_PATH=/app/config/misoc_lifecycle_matrix.xlsx \
    EXECUTION_STORE_DIR=/data/executions

USER misoc
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).status == 200 else 1)"

CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "4", \
     "--timeout", "300", "--access-logfile", "-", "--error-logfile", "-", "wsgi:app"]

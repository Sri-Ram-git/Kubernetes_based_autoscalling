FROM python:3.11-slim

WORKDIR /app

# Prevent python from buffering stdout/stderr
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py gunicorn.conf.py ./

# Shared directory for prometheus_client multiprocess metrics (cleared on every container start)
ENV PROMETHEUS_MULTIPROC_DIR=/tmp/prom_multiproc

EXPOSE 8080

CMD ["sh", "-c", "rm -rf \"$PROMETHEUS_MULTIPROC_DIR\" && mkdir -p \"$PROMETHEUS_MULTIPROC_DIR\" && exec gunicorn --config gunicorn.conf.py --workers=4 --bind=0.0.0.0:8080 --timeout=30 --access-logfile=- --error-logfile=- app:app"]

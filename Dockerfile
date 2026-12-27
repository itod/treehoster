FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    USE_WHITENOISE=1 \
    STATIC_DIR=/app/staticfiles

WORKDIR /app

COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt whitenoise>=6.6

COPY . /app/

RUN python manage.py collectstatic --noinput \
    && useradd --create-home --shell /bin/sh treehoster \
    && mkdir -p /app/.deployments /app/media /tmp/treehoster_cache \
    && chown -R treehoster:treehoster /app /tmp/treehoster_cache

USER treehoster

EXPOSE 8000

ENTRYPOINT ["python", "/app/deploy/docker_entrypoint.py"]

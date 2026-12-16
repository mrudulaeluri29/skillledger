FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

RUN useradd --create-home --uid 10001 appuser
USER appuser

ENV HOST=0.0.0.0 PORT=5000
EXPOSE 5000

ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["sh", "-c", "exec gunicorn --workers ${WEB_CONCURRENCY:-4} --bind 0.0.0.0:${PORT} --access-logfile - 'app:create_app()'"]

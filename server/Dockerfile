FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY server/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared ./shared
COPY server/app ./app
# 日程文本解析 skill 随镜像分发。
COPY skill ./skill

RUN useradd --create-home appuser \
    && mkdir -p /srv/caldav-data \
    && touch /srv/caldav-data/htpasswd \
    && chown -R appuser:appuser /srv/caldav-data \
    && chmod 644 /srv/caldav-data/htpasswd
USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv

WORKDIR /srv

COPY back/requirements.txt ./back/requirements.txt
RUN pip install --no-cache-dir -r back/requirements.txt

COPY shared ./shared
COPY back ./back
COPY skill/email-analysis/assets/output.schema.json ./skill/email-analysis/assets/output.schema.json
COPY alembic.ini ./

RUN useradd --create-home appuser \
    && mkdir -p /srv/logs \
    && chown -R appuser:appuser /srv/logs
USER appuser

EXPOSE 9000

CMD ["uvicorn", "back.app.main:app", "--host", "0.0.0.0", "--port", "9000", "--workers", "1"]

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv

WORKDIR /srv

COPY worker/requirements.txt ./worker/requirements.txt
RUN pip install --no-cache-dir -r worker/requirements.txt

COPY shared ./shared
COPY worker ./worker
# AI 研判的规则与输出 schema 随镜像分发。
COPY skill ./skill

RUN useradd --create-home appuser
USER appuser

# 中心邮箱轮询；AI / 通知 / 定时任务后续使用同一镜像的不同入口。
CMD ["python", "-m", "worker.app.ingest"]

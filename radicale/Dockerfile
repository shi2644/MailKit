FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir "radicale>=3.2,<4.0" "bcrypt>=4.1,<5.0"

COPY radicale/config /etc/radicale/config

# Radicale 启动时要求 htpasswd 存在；镜像内先放一个空文件，
# 与 api 共享卷时由先启动的一方初始化。
RUN mkdir -p /data && touch /data/htpasswd && chmod 644 /data/htpasswd

VOLUME ["/data"]
EXPOSE 5232

CMD ["radicale", "--config", "/etc/radicale/config"]

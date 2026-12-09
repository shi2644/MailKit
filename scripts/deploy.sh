#!/usr/bin/env bash
# 最小部署脚本：启动 Postgres/Redis，执行迁移，再启动 API 与管理后台。
# 用法：bash scripts/deploy.sh
set -euo pipefail

cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  echo "缺少 .env；请先执行：cp .env.example .env，并修改密码和管理员配置" >&2
  exit 1
fi

docker compose up -d postgres redis
docker compose run --rm back alembic -c alembic.ini upgrade head
docker compose up -d --build
docker compose ps

echo "API 健康检查：curl http://127.0.0.1:8000/health"
echo "管理后台：ssh -L 9000:127.0.0.1:9000 root@<server> 后访问 http://127.0.0.1:9000/admin"
echo "演示数据（可选）：docker compose run --rm back python -m back.scripts.seed_demo --reset"
echo "模拟数据（可选）：docker compose run --rm back python -m back.scripts.seed_mock --users 22 --reset"
echo "Worker（配置 QQ IMAP 后）：docker compose --profile worker up -d worker-ingest"

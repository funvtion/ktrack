# 构建时基础镜像只在 docker build 阶段需要，运行时不需要 —— 见 docs/09 5.5 交付策略。
FROM python:3.11-slim

# python:3.11-slim 里没有 gcc/git/curl：所以依赖必须全是二进制 wheel
# （requirements.txt 由 uv export 生成，带 sha256；因此绝不能用 psycopg2 源码包）
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/src \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# build context = backend/
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY src /app/src
COPY alembic.ini /app/alembic.ini
COPY migrations /app/migrations
COPY scripts/seed_db.py /app/scripts/seed_db.py

# 容器内不以 root 跑应用
RUN useradd --create-home --uid 10001 ktrack
USER ktrack

EXPOSE 8000

# workers 数按 2 核 CI/演示机估；压测调优时改这里并记进 docs/06
CMD ["uvicorn", "ktrack.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]

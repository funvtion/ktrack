# KTrack 一键任务。Linux / CI 直接用 make；Windows 若没有 make，
# 照 docs/09 里等价的原生命令执行即可（每条 target 都只做一件事，没有隐藏前置）。

ifeq ($(OS),Windows_NT)
PY = .venv/Scripts/python.exe
else
PY = .venv/bin/python
endif

COMPOSE ?= docker compose

.PHONY: help venv env infra migrate seed up ps logs down down-clean dev-api dev-web lint format type test cov ci data eval bench profile flame offline-load offline-up

help:
	@echo "开发环境    venv / env"
	@echo "起服务      dev-api（后端热重载，不依赖容器） / dev-web（vite） / infra（仅 db+cache） / up（全栈含前后端） / ps / logs / down / down-clean（连数据卷）"
	@echo "数据库      migrate（Alembic 升到 head） / seed（幂等演示数据）"
	@echo "质量门禁    lint / format / type / test / cov / ci"
	@echo "算法与数据  data（合成数据） / eval（模型评测表） / bench（向量化前后耗时） / profile（cProfile 热点） / flame（py-spy 火焰图）"
	@echo "离线复现    offline-load / offline-up（全程不需外网）"

venv:
	uv sync --extra dev

# 不用 shell 相关的 cp/copy，交给 Python 保证两个平台一致
env:
	$(PY) -c "import pathlib,shutil; pathlib.Path('.env').exists() or shutil.copyfile('.env.example','.env')"

infra: env
	$(COMPOSE) up -d db cache

migrate: env
	$(PY) -m alembic -c backend/alembic.ini upgrade head

seed: migrate
	$(PY) backend/scripts/seed_db.py

up: env
	$(COMPOSE) up -d --build

# 分离式开发：后端只依赖 db+cache（make infra），前端走 vite 代理
dev-api: env
	$(PY) backend/scripts/run_api.py

dev-web:
	cd frontend && npm run dev

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs --tail=50 api

down:
	$(COMPOSE) down

# 会删掉数据库与缓存数据，只在手册要求"干净环境"时用
down-clean:
	$(COMPOSE) down -v --remove-orphans

# src 与 scripts 一起进门禁：脚本也会被文档引用，坏了就等于复现失败
lint:
	$(PY) -m ruff check backend
	$(PY) -m black --check backend
	$(PY) -m pylint --rcfile=.pylintrc backend/src/ktrack backend/scripts

format:
	$(PY) -m ruff check --fix backend
	$(PY) -m black backend

type:
	$(PY) -m mypy backend/src backend/scripts

test:
	$(PY) -m pytest -q -m "not slow"

cov:
	$(PY) -m pytest -m "not slow" --cov --cov-report=term-missing --cov-report=html
	@echo "HTML 覆盖率报告：htmlcov/index.html（提交截图到 docs/artifacts/）"

# CI 里跑的就是这一条；push 门禁另有 -m "not slow"
ci: lint type cov

data:
	$(PY) backend/scripts/gen_data.py

eval:
	$(PY) backend/scripts/eval.py

bench:
	$(PY) backend/scripts/bench_replay.py

profile:
	$(PY) backend/scripts/profile_replay.py

# py-spy 在 Windows 上需要管理员权限；起不来就用 Linux/WSL 或 CI 里跑
flame:
	$(PY) -m py_spy record -o docs/artifacts/flamegraph-replay.svg -- $(PY) backend/scripts/bench_replay.py

offline-load:
	$(PY) backend/scripts/load_images.py

# 离线路线：tar 里只有 5 个基础镜像，api/web 仍然要本地 build，
# 所以这里必须带 --build，否则会去 pull 一个本地不存在的 registry 镜像。
offline-up: offline-load
	$(COMPOSE) up -d --build

PY ?= python3
VENV := .venv
BIN := $(VENV)/bin

.PHONY: setup dev-db dev-api dev-web test check site

setup:            ## 安装后端和前端依赖
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -e "packages/generator[dev]" -e "apps/api[dev]"
	cd apps/web && npm ci

dev-db:           ## 启动本机开发数据库（不需要 Docker），Ctrl+C 停止
	$(BIN)/python scripts/dev_db.py

dev-api:          ## 启动后端（http://localhost:8000），自动读取根目录的 .env
	set -a; if [ -f .env ]; then . ./.env; fi; set +a; \
	export CURATED_DIR="$$(pwd)/skills"; \
	cd apps/api && ../../$(BIN)/uvicorn cnskill_api.main:get_app --factory --reload --port 8000

dev-web:          ## 启动前端（http://localhost:3000）
	cd apps/web && API_ORIGIN=http://localhost:8000 npm run dev

test:             ## 后端测试
	cd packages/generator && ../../$(BIN)/pytest -q
	cd apps/api && ../../$(BIN)/pytest -q

check: test       ## 全部检查：后端测试 + 前端类型、lint、构建 + 收录库检查
	cd apps/web && npm run type-check && npm run lint && npm run build
	$(BIN)/python scripts/check.py

site:             ## 生成 cnskill.org 静态收录站到 _site/
	$(BIN)/python scripts/build_site.py

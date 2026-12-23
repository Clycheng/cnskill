# 构建上下文是仓库根目录：docker build -f apps/api/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data CNSKILL_SCHEMA_DIR=/app/packages/skill-schema CURATED_DIR=/app/skills

WORKDIR /app
COPY packages/skill-schema packages/skill-schema
COPY packages/generator packages/generator
COPY apps/api apps/api
COPY skills skills
RUN pip install ./packages/generator ./apps/api \
 && useradd --system --uid 10001 cnskill \
 && mkdir -p /data && chown cnskill /data

USER cnskill
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["uvicorn", "cnskill_api.main:get_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]

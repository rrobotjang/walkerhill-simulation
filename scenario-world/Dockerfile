FROM python:3.11-slim

WORKDIR /app

# uv 설치
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# 의존성 먼저 설치 (캐시 활용)
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# 소스 코드 복사
COPY scenario_world ./scenario_world
COPY fixtures ./fixtures

# SQLite 데이터 디렉토리
RUN mkdir -p /app/data

EXPOSE 8770

CMD ["uv", "run", "uvicorn", "scenario_world.main:app", "--host", "0.0.0.0", "--port", "8770"]

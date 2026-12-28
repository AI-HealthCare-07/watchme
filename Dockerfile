FROM python:3.12-slim AS base
ENV TZ=Asia/Seoul PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY scripts ./scripts

# 배포 전 테스트 (scripts/pre-receive가 --target test로 빌드). 실패하면 빌드가 실패한다
FROM base AS test
COPY requirements-dev.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY . .
RUN python -m pytest -q -p no:cacheprovider

FROM base
# --no-access-log: 접근 로그에 /c/<token> 경로를 남기지 않기 위해
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

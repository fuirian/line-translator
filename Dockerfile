# 한 줄 번역기 웹 서버 이미지
# 빌드: docker build -t line-translator .
# 실행: docker run --rm -p 8000:8000 --env-file .env line-translator
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000

WORKDIR /app

# 의존성 먼저 설치해서 코드만 바뀔 때는 이 단계를 캐시로 재사용한다.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY alembic.ini ./
COPY migrations ./migrations

# SQLite DB 파일을 둘 폴더 (배포에서는 DATABASE_URL로 외부 DB를 쓰는 걸 권장)
RUN mkdir -p /app/data

# root가 아닌 사용자로 실행한다.
RUN useradd --create-home --uid 10001 appuser && chown appuser /app/data
USER appuser

EXPOSE 8000

# 배포 서비스(Render, Koyeb, Cloud Run 등)가 정해주는 $PORT를 쓴다.
# 비밀값(DEEPL_API_KEY 등)은 이미지에 넣지 않고 실행할 때 환경 변수로 넘긴다.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]

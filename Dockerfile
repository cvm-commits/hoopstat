FROM python:3.12-slim

WORKDIR /app

# 한글 폰트 및 최소 런타임
RUN apt-get update && apt-get install -y --no-install-recommends fonts-nanum && rm -rf /var/lib/apt/lists/*

COPY requirements_web.txt .
RUN pip install --no-cache-dir -r requirements_web.txt

COPY db.py video_pipeline.py web_server.py rebuild_summary_cache.py hoopstat.db ./
COPY web_static ./web_static
RUN python rebuild_summary_cache.py

ENV PORT=8080
EXPOSE 8080

CMD ["sh", "-c", "uvicorn web_server:app --host 0.0.0.0 --port ${PORT:-8080}"]

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=10000

# Кириллические шрифты для четкого рендера PNG Flex-карточек купонов в облаке Linux
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements_cloud.txt .
RUN pip install --no-cache-dir -r requirements_cloud.txt

COPY analytics_core ./analytics_core
COPY cloud_bot_server.py .
COPY knowledge_base.sqlite .
COPY subscribers.json .
COPY daily_insights.json .
COPY season_stats.json .
COPY player_stats.json .

EXPOSE 10000

CMD ["sh", "-c", "uvicorn cloud_bot_server:app --host 0.0.0.0 --port ${PORT:-10000}"]

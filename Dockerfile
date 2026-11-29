# Stage 1: Build React + Vite Mini App
FROM node:20-slim AS frontend-builder
WORKDIR /build/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Python + FastAPI + aiogram + yt-dlp + ffmpeg
FROM python:3.12-slim

RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg nodejs npm git && \
    rm -rf /var/lib/apt/lists/*

# Build bgutil YouTube PO Token provider server on 127.0.0.1:4416
RUN git clone --single-branch --depth 1 https://github.com/Brainicism/bgutil-ytdlp-pot-provider.git /opt/bgutil && \
    cd /opt/bgutil/server && \
    npm ci && \
    npx tsc

WORKDIR /app/backend

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
COPY --from=frontend-builder /build/frontend/dist /app/frontend/dist

# Hugging Face Spaces runs containers with a non-root UID (1000).
RUN mkdir -p /app/backend/data/tmp_downloads && \
    chmod -R 777 /app/backend/data

ENV PYTHONUNBUFFERED=1
ENV PORT=7860

EXPOSE 7860

CMD ["sh", "-c", "node /opt/bgutil/server/build/main.js >/dev/null 2>&1 & exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]

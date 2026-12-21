# Stage 1: Build Astryx + React frontend
FROM node:22-alpine AS web-builder
WORKDIR /app/web
RUN corepack enable
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm run build

# Stage 2: Python runtime + FastAPI serving both API & web/dist
FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt fastapi uvicorn[standard] httpx pydantic python-multipart
COPY kwiki/ ./kwiki/
COPY prompts/ ./prompts/
COPY profiles/ ./profiles/
COPY examples/ ./examples/
COPY config.example.yaml ./config.example.yaml
COPY --from=web-builder /app/web/dist ./web/dist

EXPOSE 8080
CMD ["python", "-m", "kwiki", "serve", "--host", "0.0.0.0", "--port", "8080", "--demo"]

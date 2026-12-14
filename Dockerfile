FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    DISPLAY=:99 \
    JOB_PILOT_DOCKER=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    xvfb \
    x11vnc \
    novnc \
    websockify \
    fluxbox \
    fonts-liberation \
    libnss3 \
    libxss1 \
    libasound2t64 \
    libgbm1 \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt && playwright install chromium

COPY . /app
RUN tr -d '\r' < /app/docker-entrypoint.sh > /app/docker-entrypoint.sh.tmp && mv /app/docker-entrypoint.sh.tmp /app/docker-entrypoint.sh \
    && chmod +x /app/*.sh

EXPOSE 8765 6080
ENTRYPOINT ["/app/docker-entrypoint.sh"]

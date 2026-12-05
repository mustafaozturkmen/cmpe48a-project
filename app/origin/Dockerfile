# PLACEHOLDER origin: nginx serving /var/www/hls at /live/ + agent.py (TODO: real ffmpeg HLS).
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends nginx ffmpeg \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir requests==2.*
RUN mkdir -p /var/www/hls
COPY nginx.conf /etc/nginx/nginx.conf
COPY agent.py entrypoint.sh /app/
WORKDIR /app
EXPOSE 8082
CMD ["sh", "/app/entrypoint.sh"]

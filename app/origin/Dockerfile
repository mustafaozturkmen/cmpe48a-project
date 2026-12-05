# origin: nginx serving /var/www/hls at /live/ (port 8082) + the origin agent (ffmpeg HLS per broadcast).
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends nginx ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
RUN mkdir -p /var/www/hls /var/cache/ninetyplus
COPY nginx.conf /etc/nginx/nginx.conf
COPY agent.py entrypoint.sh /app/
WORKDIR /app
EXPOSE 8082
CMD ["sh", "/app/entrypoint.sh"]

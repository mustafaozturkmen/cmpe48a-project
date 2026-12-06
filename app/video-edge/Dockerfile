FROM nginx:1.27-alpine
# The official image renders /etc/nginx/templates/*.template with envsubst at start.
# Only these vars are substituted, so nginx's own $variables stay intact.
ENV NGINX_ENVSUBST_FILTER="^(WATCH_TOKEN_SECRET|ORIGIN_URL|EDGE_CACHE)$" \
    ORIGIN_URL=http://origin:8082 \
    EDGE_CACHE=on
COPY templates/default.conf.template /etc/nginx/templates/default.conf.template
EXPOSE 8081

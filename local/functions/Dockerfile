# Builds any functions/<name> dir. Build context = repo root.
#   docker build -f local/functions/Dockerfile \
#     --build-arg FUNCTION_DIR=functions/on-match-upload --build-arg TARGET=on_match_upload \
#     --build-arg SIGNATURE=cloudevent .
FROM python:3.12-slim
ARG FUNCTION_DIR
ARG TARGET
ARG SIGNATURE=http
ENV FN_TARGET=${TARGET} FN_SIGNATURE=${SIGNATURE} PORT=8080
WORKDIR /app
COPY ${FUNCTION_DIR}/ /app/
RUN pip install --no-cache-dir -r requirements.txt
CMD ["sh", "-c", "exec functions-framework --target=$FN_TARGET --signature-type=$FN_SIGNATURE --port=$PORT --host=0.0.0.0"]

# REA Spacio web version. Build context: the rea_spacio folder. data/ is never copied (confidential projects stay local).
# Stage 1: Minify first-party JS (strip comments/whitespace/local identifiers, no source maps) to protect client IP.
FROM node:22-slim AS web_minify
WORKDIR /build
COPY web ./web
RUN npx --yes esbuild@0.25.0 web/js/*.js web/js/sim/*.js --minify --outdir=web_min/js --outbase=web/js \
    && rm -rf web/js && mv web_min/js web/js && rm -rf web_min

FROM python:3.12-slim
WORKDIR /srv
COPY server.py teamwork.py traces.py ai_adapters.py expo_bridge.py ./
COPY --from=web_minify /build/web ./web
RUN useradd --system --uid 10001 spacio && mkdir -p /data && chown -R spacio /srv /data
USER spacio
ENV SPACIO_HOSTED=1 SPACIO_DATA_DIR=/data
EXPOSE 8080
CMD ["python", "server.py"]

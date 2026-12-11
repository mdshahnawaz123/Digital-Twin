# Masterplan Twin web version. Build context: the masterplan_twin folder. data/ and model files are never copied.
FROM node:22-slim AS web
WORKDIR /w
COPY web/package*.json ./
RUN npm ci
COPY web ./
# small servers (1 GB): let the build use swap instead of hitting Node's default heap limit
ENV NODE_OPTIONS=--max-old-space-size=3072
RUN npx vite build

# IFC -> fragments converter (tools/ifc2frag.mjs) used for every uploaded model and the demo project
FROM node:22-slim AS tools
WORKDIR /t
COPY tools/package*.json ./
RUN npm ci --omit=dev
COPY tools/ifc2frag.mjs ./

FROM python:3.11-slim
WORKDIR /srv
COPY --from=tools /usr/local/bin/node /usr/local/bin/node
COPY --from=tools /t ./tools
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend ./backend
COPY --from=web /w/dist ./web/dist
RUN useradd --system --uid 10001 twin && mkdir -p /data && chown -R twin /srv /data
USER twin
ENV MT_HOSTED=1 MT_AUTH_ENABLED=true MT_DATA_DIR=/data
EXPOSE 8000
WORKDIR /srv/backend
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]

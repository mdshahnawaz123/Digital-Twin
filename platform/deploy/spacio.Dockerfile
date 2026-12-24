# REA Spacio web version. Build context: the rea_spacio folder. data/ is never copied (confidential projects stay local).
FROM python:3.12-slim
WORKDIR /srv
COPY server.py teamwork.py ai_adapters.py expo_bridge.py ./
COPY web ./web
RUN useradd --system --uid 10001 spacio && mkdir -p /data && chown -R spacio /srv /data
USER spacio
ENV SPACIO_HOSTED=1 SPACIO_DATA_DIR=/data
EXPOSE 8080
CMD ["python", "server.py"]

# The Open Decompilation Library: Python standard library only, zero pip dependencies.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ODL_HOST=0.0.0.0 \
    ODL_PORT=8080 \
    ODL_DB=/data/odl.sqlite3 \
    ODL_FACTS=/data/facts \
    ODL_PROFILE=commons \
    ODL_BASE_URL=http://127.0.0.1:8080

RUN useradd --system --uid 10001 --user-group --home-dir /app --shell /usr/sbin/nologin odl \
 && mkdir -p /data \
 && chown odl:odl /data

WORKDIR /app
COPY odl/ /app/odl/
COPY profiles/ /app/profiles/
COPY probes/ /app/probes/
COPY seeds/ /app/seeds/
COPY skills/ /app/skills/
COPY RULES.md README.md pyproject.toml /app/

USER odl
VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('ODL_PORT','8080'), timeout=4)"

CMD ["sh", "-c", "FACTS_ARGS=''; if [ -n \"$ODL_FACTS\" ]; then FACTS_ARGS=\"--facts $ODL_FACTS\"; fi; exec python -m odl serve --db \"$ODL_DB\" $FACTS_ARGS --profile \"$ODL_PROFILE\" --host \"$ODL_HOST\" --port \"$ODL_PORT\" --base-url \"$ODL_BASE_URL\" --seed-probes /app/probes --seed-roadmaps /app/seeds/roadmaps.json"]

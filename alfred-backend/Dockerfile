# Backend di Alfred: FastAPI + WebSocket (/ws/agent) con agent Groq, memoria su Qdrant, SQLite su /data
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # dati persistenti (volume): database, cache, modello di embedding
    ALFRED_DB=/data/alfred.sqlite3 \
    CHECKPOINT_DB=/data/groq_memory_database.sqlite \
    FOOD_CACHE_DB=/data/food_cache.sqlite3 \
    RECIPES_CACHE_DB=/data/recipes_cache.sqlite3 \
    FASTEMBED_CACHE_PATH=/data/fastembed \
    HF_HOME=/data/huggingface \
    PORT=8088

WORKDIR /app

# prima le dipendenze (strato in cache finché requirements.txt non cambia)
COPY requirements.txt .
RUN pip install -r requirements.txt

# tutto il codice (il .dockerignore esclude .env, secrets/, test, venv e database)
COPY . .

# utente senza privilegi, proprietario solo di /data
RUN useradd --create-home --uid 10001 alfred && mkdir -p /data && chown alfred:alfred /data
USER alfred
VOLUME ["/data"]
EXPOSE 8088

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
  CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8088\")}/health', timeout=4).status == 200 else 1)"

# UN solo worker: connessioni, code e lock per utente stanno in memoria nel processo.
# La porta viene da $PORT (8088 di default; il compose la imposta a 8000 per il tuo Caddyfile).
CMD ["sh", "-c", "exec python -m uvicorn rest_new:app --host 0.0.0.0 --port ${PORT:-8088} --workers 1 --proxy-headers --forwarded-allow-ips '*' --ws-max-size 4194304"]

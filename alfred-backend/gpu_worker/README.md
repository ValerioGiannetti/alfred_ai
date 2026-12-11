# Worker GPU · Il mio corpo in 3D ad alta qualità

Il server di Alfred ricostruisce il corpo dal video a 360° anche da solo (CPU). Questo worker, su una GPU noleggiata
a ore, fa lo stesso lavoro con più dettaglio e permette di collegare un metodo neurale. Non conserva nulla: i
fotogrammi stanno in una cartella temporanea cancellata a fine richiesta, e risponde solo a chi ha il token.

## Avvio (es. RunPod / Vast.ai / Lambda, qualsiasi GPU NVIDIA con 8+ GB)

```bash
# dalla radice del backend
docker build -f gpu_worker/Dockerfile -t alfred-gpu-worker .
docker run --gpus all -p 8443:8443 -e WORKER_TOKEN=$(openssl rand -hex 32) alfred-gpu-worker
curl http://IP:8443/health
```

Sul server di Alfred, nel `.env`:

```
BODY_GPU_URL=https://IP-o-nome:8443
BODY_GPU_TOKEN=<lo stesso WORKER_TOKEN>
```

e `docker compose up -d alfred`. Se il worker è spento o non risponde entro `BODY_GPU_TIMEOUT`, Alfred ricostruisce
sulla CPU: noleggi la GPU solo quando vuoi la qualità alta.

**Trasporto sicuro.** I fotogrammi del tuo corpo viaggiano verso il worker: usa HTTPS (Caddy davanti al worker,
oppure `--ssl-certfile/--ssl-keyfile` di uvicorn) o un tunnel SSH
(`ssh -N -L 8443:localhost:8443 root@GPU` dal server e `BODY_GPU_URL=http://localhost:8443`).

## Collegare un metodo neurale

Imposta `RECON_CMD` con un comando che legge i JPEG da `{frames}` e scrive `{out}/mesh.ply` (colori per vertice,
metri, z in alto, fronte verso −y; `{height}` è l'altezza in cm per la scala). Esempi di famiglie adatte:
ricostruzione di persone vestite da poche viste, oppure Gaussian splatting dal video seguito dall'estrazione della
mesh. Ogni progetto ha la sua licenza (molti sono solo per uso non commerciale): per uso personale vanno bene, ma
controllala prima di installarlo. Esempio:

```
RECON_CMD="python /opt/metodo/run.py --images {frames} --out {out} --height {height}"
RECON_TIMEOUT=600
```

## API

`POST /reconstruct` (Bearer token) con `{"frames": [jpeg base64 ×12–48], "heightCm": 178}` →
`{"ply": "<base64>", "info": {...}}` · `GET /health`.

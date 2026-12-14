# syntax=docker/dockerfile:1
# Worker GPU di Alfred per il corpo 3D. Build dalla radice del backend:
#   docker build -f gpu_worker/Dockerfile -t alfred-gpu-worker .
FROM nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 DEBIAN_FRONTEND=noninteractive \
    BODY_SEG_MODEL=/opt/models/u2net_human_seg.onnx
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip libgl1 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
ADD --chmod=644 https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net_human_seg.onnx /opt/models/u2net_human_seg.onnx
COPY gpu_worker/requirements.txt /tmp/req.txt
RUN pip3 install -r /tmp/req.txt

WORKDIR /app
COPY alfred_agents/body/__init__.py alfred_agents/body/capture.py alfred_agents/body/gpu.py \
     alfred_agents/body/avatar.py alfred_agents/body/
COPY gpu_worker/app.py gpu_worker/app.py
EXPOSE 8443
# HTTPS consigliato: dietro Caddy, o con --ssl-certfile/--ssl-keyfile; in alternativa un tunnel SSH dal server
CMD ["python3", "-m", "uvicorn", "gpu_worker.app:app", "--host", "0.0.0.0", "--port", "8443"]

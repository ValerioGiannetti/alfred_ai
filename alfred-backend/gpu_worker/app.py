"""Worker GPU per la ricostruzione 3D del corpo ad alta qualità (da noleggiare a ore: RunPod, Vast.ai, Lambda…).

Riceve dal server di Alfred i fotogrammi del giro a 360° e restituisce una mesh colorata (PLY). Non tiene nulla:
lavora in una cartella temporanea che cancella alla fine. Accetta solo chi ha il token (WORKER_TOKEN).

Motori:
- predefinito: lo stesso visual hull del server, ma a risoluzione doppia (voxel 6 mm) e con la segmentazione su
  GPU (onnxruntime-gpu);
- RECON_CMD: un comando esterno per un metodo neurale (ricostruzione di persone vestite da più viste, Gaussian
  splatting, …). Riceve {frames} (cartella dei JPEG), {out} (cartella di uscita), {height} (cm); deve scrivere
  {out}/mesh.ply con i colori per vertice, in metri, z in alto, fronte verso −y. Vedi README.md.
"""
from __future__ import annotations

import base64
import hmac
import os
import shlex
import subprocess
import tempfile
import time
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from alfred_agents.body import capture
from alfred_agents.body.gpu import to_ply

TOKEN = os.environ.get("WORKER_TOKEN", "")
RECON_CMD = os.environ.get("RECON_CMD", "")
RECON_TIMEOUT = int(os.environ.get("RECON_TIMEOUT", "600"))
VOXEL = float(os.environ.get("RECON_VOXEL", "0.006"))

app = FastAPI(title="Alfred · worker GPU corpo 3D")


class Job(BaseModel):
    frames: list[str] = Field(min_length=capture.MIN_FRAMES, max_length=capture.MAX_FRAMES)
    heightCm: float = Field(ge=120, le=230)
    quality: str = "alta"


@app.get("/health")
def health():
    return {"ok": True, "engine": "cmd" if RECON_CMD else "visual_hull", "voxel": VOXEL}


@app.post("/reconstruct")
def reconstruct(job: Job, authorization: str | None = Header(default=None)):
    if not TOKEN or not authorization or not hmac.compare_digest(authorization, f"Bearer {TOKEN}"):
        raise HTTPException(status_code=401)
    t0 = time.time()
    if RECON_CMD:
        with tempfile.TemporaryDirectory() as tmp:
            fdir, out = Path(tmp, "frames"), Path(tmp, "out")
            fdir.mkdir(), out.mkdir()
            for i, b in enumerate(job.frames):
                (fdir / f"{i:03d}.jpg").write_bytes(base64.b64decode(b))
            cmd = RECON_CMD.format(frames=shlex.quote(str(fdir)), out=shlex.quote(str(out)), height=job.heightCm)
            r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=RECON_TIMEOUT)
            ply = out / "mesh.ply"
            if r.returncode != 0 or not ply.exists():
                raise HTTPException(status_code=500, detail=(r.stderr or "nessuna mesh")[-500:])
            return {"ply": base64.b64encode(ply.read_bytes()).decode(),
                    "info": {"motore_gpu": "cmd", "secondi": round(time.time() - t0, 1),
                             "fotogrammi": len(job.frames)}}
    try:
        frames = capture.decode_frames(job.frames, max_side=1280)
        res = capture.reconstruct(frames, job.heightCm, voxel=VOXEL)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    info = dict(res["info"], motore_gpu="visual_hull", secondi=round(time.time() - t0, 1))
    return {"ply": base64.b64encode(to_ply(res["mesh"], res["colors"])).decode(), "info": info}

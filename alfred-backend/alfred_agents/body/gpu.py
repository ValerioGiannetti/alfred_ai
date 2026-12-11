"""Client del worker GPU per la ricostruzione 3D ad alta qualità (vedi gpu_worker/).

Protocollo: POST {url}/reconstruct, Bearer token, JSON {frames: [jpeg base64], heightCm, quality}
→ {ply: base64 di una mesh PLY con colori per vertice (metri, z in alto, fronte verso −y), info: {...}}.
Se il worker non è configurato, non risponde o sbaglia, si torna alla ricostruzione su CPU.
"""
from __future__ import annotations

import base64
import io
import logging

import httpx
import numpy as np

log = logging.getLogger(__name__)


async def remote_reconstruct(url: str, token: str, frames_b64: list[str], height_cm: float,
                             timeout: float = 240, client: httpx.AsyncClient | None = None) -> dict | None:
    import trimesh
    own = client is None
    client = client or httpx.AsyncClient(timeout=timeout)
    try:
        r = await client.post(url.rstrip("/") + "/reconstruct", headers={"Authorization": f"Bearer {token}"},
                              json={"frames": frames_b64, "heightCm": height_cm, "quality": "alta"})
        if r.status_code != 200:
            log.warning("Worker GPU: HTTP %s %s", r.status_code, r.text[:200])
            return None
        d = r.json()
        mesh = trimesh.load(io.BytesIO(base64.b64decode(d["ply"])), file_type="ply", process=False)
        colors = np.asarray(mesh.visual.vertex_colors)[:, :3].astype(np.uint8) \
            if getattr(mesh.visual, "vertex_colors", None) is not None else np.full((len(mesh.vertices), 3), 200, np.uint8)
        info = dict(d.get("info") or {})
        info["motore"] = "gpu"
        return {"mesh": mesh, "colors": colors, "info": info}
    except Exception:
        log.warning("Worker GPU non raggiungibile: ricostruzione su CPU", exc_info=True)
        return None
    finally:
        if own:
            await client.aclose()


def to_ply(mesh, colors) -> bytes:
    import trimesh
    m = trimesh.Trimesh(mesh.vertices, mesh.faces, process=False,
                        vertex_colors=np.hstack([colors, np.full((len(colors), 1), 255)]).astype(np.uint8))
    return m.export(file_type="ply")

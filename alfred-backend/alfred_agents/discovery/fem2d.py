"""Elementi finiti 2D (stato piano di tensione) su griglia regolare di quadrilateri bilineari.

Serve al verificatore della staffa e al riferimento di ottimizzazione topologica classica (SIMP). Unità: mm, N,
MPa. Nodo (i, j) con i lungo x e j lungo y (y verso l'alto): id = j·(nx+1) + i. Elemento (ex, ey): nodi in senso
antiorario dal basso a sinistra.
"""
from __future__ import annotations

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve

NU = 0.3
G = 1 / np.sqrt(3)
_XI = np.array([-1, 1, 1, -1], float)
_ETA = np.array([-1, -1, 1, 1], float)


def _B(xi: float, eta: float, h: float) -> np.ndarray:
    dN_dxi = _XI * (1 + eta * _ETA) / 4
    dN_deta = _ETA * (1 + xi * _XI) / 4
    dx, dy = dN_dxi * 2 / h, dN_deta * 2 / h
    B = np.zeros((3, 8))
    B[0, 0::2] = dx
    B[1, 1::2] = dy
    B[2, 0::2] = dy
    B[2, 1::2] = dx
    return B


def _D(E: float) -> np.ndarray:
    return E / (1 - NU ** 2) * np.array([[1, NU, 0], [NU, 1, 0], [0, 0, (1 - NU) / 2]])


def element_stiffness(h: float, t: float) -> np.ndarray:
    """Rigidezza di un elemento con E = 1 (si scala con il modulo di ogni elemento)."""
    D = _D(1.0)
    K = np.zeros((8, 8))
    for xi in (-G, G):
        for eta in (-G, G):
            B = _B(xi, eta, h)
            K += B.T @ D @ B * (h / 2) ** 2 * t
    return K


class Grid:
    def __init__(self, nx: int, ny: int, h: float, t: float):
        self.nx, self.ny, self.h, self.t = nx, ny, h, t
        self.KE = element_stiffness(h, t)
        ex, ey = np.meshgrid(np.arange(nx), np.arange(ny))          # [ey, ex]
        n0 = (ey * (nx + 1) + ex).ravel()
        nodes = np.stack([n0, n0 + 1, n0 + nx + 2, n0 + nx + 1], axis=1)
        self.edof = np.repeat(nodes * 2, 2, axis=1) + np.tile([0, 1], 4)
        self.ndof = 2 * (nx + 1) * (ny + 1)
        self.iK = np.repeat(self.edof, 8, axis=1).ravel()
        self.jK = np.tile(self.edof, (1, 8)).ravel()
        self.B0 = _B(0, 0, h)

    def node(self, i: int, j: int) -> int:
        return j * (self.nx + 1) + i

    def solve(self, Ee: np.ndarray, fixed: np.ndarray, F: np.ndarray) -> np.ndarray:
        """Ee: modulo per elemento (ny·nx, ordine riga per riga dal basso). Ritorna gli spostamenti."""
        sK = (self.KE.ravel()[None, :] * Ee[:, None]).ravel()
        K = coo_matrix((sK, (self.iK, self.jK)), shape=(self.ndof, self.ndof)).tocsc()
        free = np.setdiff1d(np.arange(self.ndof), fixed)
        u = np.zeros(self.ndof)
        Kf = K[free][:, free]
        u[free] = spsolve(Kf, F[free])
        return u

    def von_mises(self, u: np.ndarray, Ee: np.ndarray) -> np.ndarray:
        ue = u[self.edof]                                   # (nel, 8)
        eps = ue @ self.B0.T                                # (nel, 3)
        D = _D(1.0)
        s = (eps @ D.T) * Ee[:, None]
        return np.sqrt(s[:, 0] ** 2 - s[:, 0] * s[:, 1] + s[:, 1] ** 2 + 3 * s[:, 2] ** 2)

    def compliance_sens(self, u: np.ndarray) -> np.ndarray:
        ue = u[self.edof]
        return np.einsum("ij,jk,ik->i", ue, self.KE, ue)

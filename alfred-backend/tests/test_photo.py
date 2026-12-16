"""Foto in chat (photo.py): il modello di visione descrive, il resto è un messaggio normale; PDF scansionati."""
from __future__ import annotations

import base64
import io
from types import SimpleNamespace

import pytest

from alfred_agents.photo import PhotoError, PhotoReader, attach_description

JPEG = base64.b64encode(b"\xff\xd8\xff\xe0" + b"0" * 2000).decode()


class FakeCompletions:
    def __init__(self, answer="Una pianta di basilico con foglie gialle.", fail=False):
        self.answer, self.fail, self.calls = answer, fail, []

    async def create(self, **kw):
        self.calls.append(kw)
        if self.fail:
            raise TimeoutError("lento")
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.answer))])


def _reader(**kw):
    comp = FakeCompletions(**kw)
    return PhotoReader(client=SimpleNamespace(chat=SimpleNamespace(completions=comp)), model="vision"), comp


async def test_descrive_la_foto_con_la_domanda():
    r, comp = _reader(answer="<think>bla</think>Una pianta di basilico.")
    out = await r.describe(JPEG, "image/jpeg", "perché ha le foglie gialle?")
    assert out == "Una pianta di basilico."                       # il «ragionamento» si toglie
    content = comp.calls[0]["messages"][0]["content"]
    assert "perché ha le foglie gialle?" in content[0]["text"] and "TRASCRIVI" in content[0]["text"]
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


async def test_foto_non_valida_o_modello_giu():
    r, _ = _reader()
    with pytest.raises(PhotoError, match="formato"):
        await r.describe(JPEG, "image/gif", "x")
    r, _ = _reader(fail=True)
    with pytest.raises(PhotoError, match="non raggiungibile"):
        await r.describe(JPEG, "image/jpeg", "x")


def test_messaggio_per_gli_esperti():
    t = attach_description("", "Un modulo F24 con i campi…")
    assert t.startswith("Cos'è questo?") and "[Foto allegata dall'utente." in t and "F24" in t


async def test_pdf_scansionato_letto_pagina_per_pagina():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (300, 400), "white").save(buf, "PDF", save_all=True,
                                               append_images=[Image.new("RGB", (300, 400), "white")])
    r, comp = _reader(answer="CONTRATTO DI LOCAZIONE art. 1")
    text, n, total = await r.ocr_pdf(buf.getvalue())
    assert (n, total) == (2, 2) and "[pagina 1]" in text and "[pagina 2]" in text and "LOCAZIONE" in text
    assert len(comp.calls) == 2

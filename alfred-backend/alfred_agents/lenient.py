"""Tool "tolleranti" per i modelli su Groq.

Groq controlla gli argomenti delle chiamate ai tool contro lo schema JSON PRIMA di passarli ad Alfred. Alcuni
modelli (Qwen) a volte scrivono in stile Python: `True` invece di `true`, `"3"` invece di `3`, una lista come
stringa `'["relax", "città"]'`. Risultato: errore 400 `tool_use_failed` e l'agent si ferma.

Qui ogni campo non testuale accetta ANCHE una stringa nello schema inviato a Groq. Un validatore la riconverte
nel tipo giusto prima che il tool parta: per la funzione Python non cambia niente. I campi testuali restano come sono.
"""
from __future__ import annotations

import ast
import json
import re
import types
import typing
from typing import Annotated, Any, Literal

from langchain_core.tools import BaseTool
from pydantic import BaseModel, BeforeValidator, Field, create_model

_NUM = re.compile(r"-?\d+(\.\d+)?")


def _kinds(ann: Any) -> set[str]:
    """Tipi "base" contenuti in un'annotazione: bool, int, float, list, dict, model, str."""
    origin = typing.get_origin(ann)
    if ann in (None, type(None)):
        return set()
    if origin is Annotated:
        return _kinds(typing.get_args(ann)[0])
    if origin in (typing.Union, types.UnionType):
        out: set[str] = set()
        for a in typing.get_args(ann):
            out |= _kinds(a)
        return out
    if origin is Literal:
        return {"str" if all(isinstance(x, str) for x in typing.get_args(ann)) else "int"}
    if origin in (list, set, tuple) or ann in (list, set, tuple):
        return {"list"}
    if origin is dict or ann is dict:
        return {"dict"}
    if ann is bool:
        return {"bool"}
    if ann in (int, float):
        return {"num"}
    if isinstance(ann, type) and issubclass(ann, BaseModel):
        return {"dict"}
    if ann is str:
        return {"str"}
    return {"other"}


def coerce(v: Any) -> Any:
    """Stringa scritta "alla Python" → valore JSON. Tutto il resto passa invariato."""
    if not isinstance(v, str):
        return v
    s = v.strip()
    low = s.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("none", "null"):
        return None
    if s[:1] in "[{":
        for parse in (json.loads, ast.literal_eval):
            try:
                return parse(s)
            except (ValueError, SyntaxError):
                continue
        return v
    if _NUM.fullmatch(s):
        return float(s) if "." in s else int(s)
    return v


def lenient_model(model: type[BaseModel]) -> type[BaseModel]:
    fields: dict[str, Any] = {}
    changed = False
    for name, info in model.model_fields.items():
        if _kinds(info.annotation) <= {"str"}:
            fields[name] = (info.annotation, info)
            continue
        changed = True
        kw: dict[str, Any] = {"description": info.description}
        if info.default_factory is not None:
            kw["default_factory"] = info.default_factory
        elif not info.is_required():
            kw["default"] = info.default
        # "| str" nel tipo (così lo schema per Groq accetta la stringa anche nelle copie fatte da LangChain);
        # il validatore la riconverte prima del controllo vero
        fields[name] = (Annotated[info.annotation | str, BeforeValidator(coerce)], Field(**kw))
    if not changed:
        return model
    return create_model(model.__name__, __doc__=model.__doc__, **fields)


def lenient_tools(tools: list[BaseTool]) -> list[BaseTool]:
    out = []
    for t in tools:
        schema = getattr(t, "args_schema", None)
        if isinstance(schema, type) and issubclass(schema, BaseModel):
            new = lenient_model(schema)
            if new is not schema:
                t = t.model_copy(update={"args_schema": new})
        out.append(t)
    return out

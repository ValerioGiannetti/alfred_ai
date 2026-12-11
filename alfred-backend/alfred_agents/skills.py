"""Registro delle skill: ogni cartella in skills/ con un SKILL.md è un agent.

    skills/
      alfred/SKILL.md                 ← il maggiordomo (risposte dirette e regole di smistamento)
      nutritionist/SKILL.md
      nutritionist/references/*.md    ← approfondimenti
      ...

Frontmatter:
    name:        nome dell'agent (usato dal router)
    description: QUANDO usarlo. È ciò che legge il router per decidere: scrivila con cura.
    label:       nome mostrato nella chat dell'app (es. "Nutrizionista")
    domain:      nutrition | training | concierge | (vuoto = solo testo)

Le references piccole (< INLINE_LIMIT caratteri in totale) vengono incluse direttamente nel prompt: una chiamata
in più per leggere 1 KB costa più tempo dei token che fa risparmiare. Quelle grandi restano su richiesta con il
tool `read_reference`.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

INLINE_LIMIT = 6000
_FM = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.S)


@dataclass
class Skill:
    name: str
    description: str
    label: str
    domain: str | None
    body: str
    references: dict[str, str] = field(default_factory=dict)  # nome file → testo (solo quelle non incluse)
    character: str = ""   # skills/_carattere.md, uguale per tutta la squadra (in testa: prefisso stabile per la cache)

    @property
    def prompt(self) -> str:
        return f"{self.character}\n\n{self.body}" if self.character else self.body


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    m = _FM.match(text)
    if not m:
        return {}, text.strip()
    meta: dict[str, str] = {}
    key = None
    for line in m.group(1).splitlines():
        if re.match(r"^[A-Za-z_][\w-]*\s*:", line):
            key, _, val = line.partition(":")
            key = key.strip()
            meta[key] = val.strip().strip('"').strip("'")
        elif key and line.startswith((" ", "\t")):  # valore su più righe
            meta[key] = (meta[key] + " " + line.strip()).strip()
    return meta, text[m.end():].strip()


def load_skill(folder: Path) -> Skill:
    meta, body = parse_frontmatter((folder / "SKILL.md").read_text(encoding="utf-8"))
    if not meta.get("description"):
        raise ValueError(f"{folder}/SKILL.md: manca 'description' nel frontmatter (serve al router)")
    refs_dir = folder / "references"
    refs = {p.name: parse_frontmatter(p.read_text(encoding="utf-8"))[1]
            for p in sorted(refs_dir.glob("*.md"))} if refs_dir.is_dir() else {}
    lazy: dict[str, str] = {}
    if refs and sum(len(t) for t in refs.values()) <= INLINE_LIMIT:
        body += "".join(f"\n\n<!-- references/{n} -->\n{t}" for n, t in refs.items())
    else:
        lazy = refs
        if refs:
            body += "\n\n## Approfondimenti disponibili\nUsa il tool `read_reference` con uno di questi file: " + \
                    ", ".join(refs)
    return Skill(name=meta.get("name", folder.name), description=meta["description"],
                 label=meta.get("label", folder.name), domain=meta.get("domain") or None,
                 body=body, references=lazy)


class SkillRegistry:
    def __init__(self, root: Path, orchestrator: str = "alfred"):
        self.root = root
        self.orchestrator_name = orchestrator
        self.skills: dict[str, Skill] = {}
        self.reload()

    def reload(self) -> None:
        skills = {}
        for folder in sorted(p for p in self.root.iterdir() if (p / "SKILL.md").is_file()):
            s = load_skill(folder)
            skills[s.name] = s
        if self.orchestrator_name not in skills:
            raise FileNotFoundError(f"Manca la skill dell'orchestratore: {self.root}/{self.orchestrator_name}/SKILL.md")
        # carattere comune: stesso tono per Alfred e per tutti gli esperti, modificabile senza toccare il codice
        character_file = self.root / "_carattere.md"
        character = character_file.read_text(encoding="utf-8").strip() if character_file.is_file() else ""
        for s in skills.values():
            s.character = character
        self.skills = skills
        log.info("Skill caricate: %s", ", ".join(skills))

    @property
    def orchestrator(self) -> Skill:
        return self.skills[self.orchestrator_name]

    @property
    def experts(self) -> dict[str, Skill]:
        return {n: s for n, s in self.skills.items() if n != self.orchestrator_name}

    def catalog(self) -> str:
        """Elenco per il router, costruito dalle description."""
        return "\n".join(f"- {n}: {s.description}" for n, s in self.experts.items())

    def label(self, name: str) -> str:
        s = self.skills.get(name)
        return s.label if s else name


def address_line(profile: dict | None) -> str:
    """Come Alfred si rivolge a questa persona, deciso dal profilo e non lasciato al modello:
    adulti → "signore"/"signora" e del Lei; ragazzi di casa → per nome e del tu."""
    p = profile or {}
    name = str(p.get("name") or "").strip()
    try:
        minor = p.get("age") is not None and int(p["age"]) < 18
    except (TypeError, ValueError):
        minor = False
    if minor and name:
        return f"Ti rivolgi a {name} per nome e gli dai del tu (è un ragazzo di casa)."
    title = "signora" if str(p.get("sex") or "").upper().startswith("F") else "signore"
    return (f"Ti rivolgi all'utente con «{title}» e gli dai del Lei, anche nei saluti (\"Buongiorno, {title}.\", \"Buonasera, {title}.\"): "
            "non usare il suo nome di battesimo e non dargli del tu.")

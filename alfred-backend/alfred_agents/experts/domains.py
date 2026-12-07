"""Le discipline degli esperti e le loro fonti. Per aggiungere un esperto (biochimica, elettrotecnica…) si
aggiunge una voce qui, una skill in skills/<nome>/ e i suoi strumenti: corpus, indice e aggiornamento settimanale
funzionano da soli.

Le fonti aperte sono scelte per licenza:
- Wikipedia (it, en): CC BY-SA;
- arXiv: i riassunti sono CC0; il testo completo solo per gli articoli con licenza CC BY, CC BY-SA o CC0;
- OpenStax: libri universitari CC BY 4.0, sorgenti su GitHub;
- cartella "miei" dell'utente: manuali, dispense e norme che possiede, solo per il suo modello privato.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class DomainSources:
    name: str
    label: str
    wiki: dict[str, tuple[str, ...]] = field(default_factory=dict)      # lingua → categorie
    wiki_depth: int = 2
    arxiv_sets: tuple[str, ...] = ()
    arxiv_categories: tuple[str, ...] = ()
    arxiv_keywords: tuple[str, ...] = ()       # almeno una nel titolo o nel riassunto (vuoto = tutte)
    openstax: tuple[str, ...] = ()             # repository GitHub owner/nome
    openstax_keywords: tuple[str, ...] = ()    # moduli da tenere (vuoto = tutti)


MECCANICA = DomainSources(
    name="meccanica",
    label="Ingegneria meccanica",
    wiki={
        "it": ("Meccanica classica", "Meccanica dei solidi", "Scienza delle costruzioni", "Meccanica applicata",
               "Ingegneria meccanica", "Termodinamica", "Fluidodinamica", "Organi di macchine",
               "Scienza dei materiali", "Resistenza dei materiali", "Tribologia", "Vibrazioni"),
        "en": ("Classical mechanics", "Solid mechanics", "Structural engineering", "Mechanical engineering",
               "Machine elements", "Fluid mechanics", "Thermodynamics", "Materials science", "Tribology",
               "Mechanical vibrations", "Continuum mechanics", "Heat transfer"),
    },
    arxiv_sets=("physics", "cs", "eess"),
    arxiv_categories=("physics.class-ph", "physics.flu-dyn", "physics.app-ph", "cond-mat.mtrl-sci",
                      "cond-mat.soft", "cs.CE", "eess.SY"),
    arxiv_keywords=("beam", "plate", "shell", "fatigue", "fracture", "stress", "strain", "elastic", "plastic",
                    "buckling", "vibration", "gear", "bearing", "shaft", "weld", "bolt", "finite element",
                    "structural", "mechanical", "tribolog", "friction", "wear", "turbulen", "heat transfer",
                    "thermal", "composite", "lattice", "additive manufacturing", "machining", "spring",
                    "creep", "damping", "rotor", "fluid", "pump", "turbine", "engine"),
    openstax=("openstax/osbooks-university-physics-bundle",),
    openstax_keywords=("force", "newton", "motion", "work", "energy", "momentum", "rotation", "torque",
                       "equilibrium", "elasticity", "gravitation", "fluid", "oscillation", "wave", "temperature",
                       "heat", "thermodynamic", "kinetic theory", "statics"),
)

DOMAINS: dict[str, DomainSources] = {d.name: d for d in (MECCANICA,)}


def get(name: str) -> DomainSources:
    if name not in DOMAINS:
        raise KeyError(f"disciplina '{name}' sconosciuta: {', '.join(DOMAINS)}")
    return DOMAINS[name]

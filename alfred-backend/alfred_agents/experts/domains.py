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

ELETTRICA = DomainSources(
    name="elettrica",
    label="Ingegneria elettrica ed elettronica",
    wiki={
        "it": ("Elettrotecnica", "Elettronica", "Circuiti elettrici", "Componenti elettronici", "Impianti elettrici",
               "Macchine elettriche", "Elettronica di potenza", "Microcontrollori", "Sensori", "Batterie",
               "Teoria dei segnali", "Telecomunicazioni"),
        "en": ("Electrical engineering", "Electronic engineering", "Electrical circuits", "Electronic components",
               "Power electronics", "Electric motors", "Microcontrollers", "Sensors", "Rechargeable batteries",
               "Analog circuits", "Digital electronics", "Electrical wiring", "Signal processing"),
    },
    arxiv_sets=("eess", "physics", "cs"),
    arxiv_categories=("eess.SY", "eess.SP", "eess.AS", "physics.app-ph", "cs.AR", "cs.ET"),
    arxiv_keywords=("circuit", "converter", "inverter", "amplifier", "filter", "power electronics", "battery",
                    "motor", "pcb", "antenna", "sensor", "microcontroller", "embedded", "low-power", "adc", "dac",
                    "pll", "mosfet", "gan", "sic", "transformer", "grid", "photovoltaic", "emc", "wireless",
                    "energy harvesting", "bluetooth", "rf"),
    openstax=("openstax/osbooks-university-physics-bundle",),
    openstax_keywords=("electric", "charge", "current", "resistance", "circuit", "capacitance", "capacitor",
                       "inductance", "magnetic", "electromagnetic", "alternating", "induction", "dielectric",
                       "potential"),
)

INFORMATICA = DomainSources(
    name="informatica",
    label="Ingegneria informatica",
    wiki={
        "it": ("Algoritmi", "Strutture dati", "Ingegneria del software", "Linguaggi di programmazione",
               "Basi di dati", "Sistemi operativi", "Reti di calcolatori", "Sicurezza informatica",
               "Calcolo parallelo", "Teoria della complessità computazionale", "Apprendimento automatico"),
        "en": ("Algorithms", "Data structures", "Software engineering", "Software design patterns",
               "Programming languages", "Databases", "Operating systems", "Computer networking",
               "Distributed computing", "Computational complexity theory", "Machine learning", "Compilers",
               "Concurrency (computer science)"),
    },
    arxiv_sets=("cs",),
    arxiv_categories=("cs.DS", "cs.SE", "cs.DC", "cs.PL", "cs.DB", "cs.OS", "cs.NI", "cs.CR", "cs.LG", "cs.PF"),
    arxiv_keywords=("algorithm", "data structure", "complexity", "software", "testing", "refactoring", "compiler",
                    "concurrency", "distributed", "database", "query", "index", "cache", "performance",
                    "scheduling", "consensus", "verification", "type system", "microservice", "api",
                    "benchmark", "llm", "code generation", "security", "vulnerability"),
    openstax=("openstax/osbooks-introduction-python-programming", "openstax/osbooks-data-science"),
)

BIOCHIMICA = DomainSources(
    name="biochimica",
    label="Ingegneria biochimica e biotecnologie",
    wiki={
        "it": ("Biochimica", "Enzimologia", "Biologia molecolare", "Biotecnologie", "Metabolismo", "Proteine",
               "Acidi nucleici", "Ingegneria genetica", "Bioreattori", "Microbiologia", "Chimica organica",
               "Tecniche di laboratorio"),
        "en": ("Biochemistry", "Enzymes", "Molecular biology", "Biotechnology", "Metabolism", "Proteins",
               "Nucleic acids", "Genetic engineering", "Bioreactors", "Biochemical engineering",
               "Laboratory techniques", "Chromatography", "Polymerase chain reaction"),
    },
    arxiv_sets=("q-bio", "physics"),
    arxiv_categories=("q-bio.BM", "q-bio.MN", "q-bio.QM", "q-bio.SC", "physics.bio-ph", "physics.chem-ph"),
    arxiv_keywords=("enzyme", "protein", "kinetic", "metabolic", "bioreactor", "fermentation", "dna", "rna",
                    "folding", "binding", "ligand", "pathway", "biosensor", "assay", "expression", "crispr",
                    "sequence", "molecular dynamics", "biocatal", "purification"),
    openstax=("openstax/osbooks-biology-bundle", "openstax/osbooks-chemistry-bundle",
              "openstax/osbooks-microbiology"),
    openstax_keywords=("enzyme", "protein", "metabol", "dna", "rna", "gene", "cell", "membrane", "acid", "base",
                       "buffer", "solution", "kinetic", "equilibrium", "thermodynamic", "bond", "molecule",
                       "biotechnology", "respiration", "photosynthesis"),
)

DOMAINS: dict[str, DomainSources] = {d.name: d for d in (MECCANICA, ELETTRICA, INFORMATICA, BIOCHIMICA)}


def get(name: str) -> DomainSources:
    if name not in DOMAINS:
        raise KeyError(f"disciplina '{name}' sconosciuta: {', '.join(DOMAINS)}")
    return DOMAINS[name]

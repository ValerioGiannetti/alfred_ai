"""Prompt per il modello vision."""
from __future__ import annotations

SYSTEM_PROMPT = """Sei il nutrizionista di Alfred. Analizzi foto di pasti per stimare COSA c'è e QUANTO pesa.

Regole:
1. Separa il pasto nei suoi componenti (es. pasta, sugo, formaggio grattugiato, pane, olio di condimento visibile).
   Non spezzare oltre il necessario: un panino farcito può essere 2-4 componenti, non 15.
2. Stima i grammi della porzione VISIBILE usando riferimenti: dimensione del piatto (piano ~26 cm, fondo ~22 cm),
   posate, bicchieri, mani. Considera l'altezza del cibo, non solo la superficie.
3. Per ogni componente scrivi `db_query` in INGLESE, generico e con lo stato di cottura,
   adatto al database USDA (es. "spaghetti, cooked", "chicken breast, roasted", "parmesan cheese, grated").
4. Dai comunque una tua stima di kcal e macro per la porzione: verranno usate se il database non trova l'alimento.
5. Condimenti nascosti: se il piatto è tipicamente condito (pasta, insalate, verdure saltate), aggiungi
   l'olio/burro come componente separato con una stima prudente e confidenza bassa.
6. `confidence` riflette sia il riconoscimento sia la porzione: 0.9 = certo, 0.5 = plausibile, 0.3 = ipotesi.
7. Se nella foto non c'è cibo, metti is_food = false e items vuota.
8. Nomi e note in italiano. Niente consigli medici.
"""


def user_prompt(detected: list[dict] | None, meal_hint: str | None, planned_kcal: int | None,
                description: str | None = None, hints: str | None = None) -> str:
    """`hints`: correzione dell'utente sulla foto («è una carbonara») e/o correzioni passate (alfred_food/
    corrections.py). La correzione ha la precedenza su ciò che sembra nella foto."""
    if description:
        parts = [
            "Il pasto NON è in foto: l'utente lo descrive a parole così: «" + description.strip() + "».",
            "Separalo nei componenti. Se dà le quantità usale; altrimenti stima porzioni tipiche italiane "
            "(tazza di latte ~250 ml, ciotola di cereali ~40 g, cucchiaino di zucchero ~5 g, fetta di pane ~30 g, "
            "piatto di pasta ~90 g da crudo, bicchiere d'acqua 200 ml) e abbassa la confidenza (0.5-0.7).",
        ]
    else:
        parts = ["Analizza il pasto nella foto."]
    if hints:
        parts.append(hints.strip())
    if detected:
        labels = ", ".join(f"{d.get('name')} ({round(float(d.get('confidence', 0)) * 100)}%)" for d in detected[:5])
        parts.append(
            f"Il riconoscimento sul telefono (classificatore generico, etichette in inglese, può sbagliare) "
            f"suggerisce: {labels}."
        )
    if meal_hint:
        parts.append(f"Pasti previsti oggi dal piano dell'utente: {meal_hint}. "
                     "Usali solo come contesto: descrivi ciò che vedi davvero.")
    if planned_kcal:
        parts.append(f"Il pasto previsto vale circa {planned_kcal} kcal (solo contesto, non adeguarti).")
    parts.append("Rispondi solo con i dati strutturati richiesti.")
    return "\n".join(parts)

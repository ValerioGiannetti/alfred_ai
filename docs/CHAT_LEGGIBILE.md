# Chat leggibile: tabelle e formattazione nelle risposte (app Android)

## Il problema

Nella chat Android le risposte di Alfred e degli esperti erano un `Text` semplice: tabelle (`| … |`),
`**grassetto**` e titoli (`###`) comparivano come testo grezzo. Si vedeva soprattutto con il Business (conti,
metriche, scenari), ma vale per ogni esperto che risponde con una tabella. L'app per PC li impaginava già
(`Alfred-desktop/lib/ui/widgets/markdown.dart`).

## Cosa cambia

### `ui/components/Markdown.kt` (`MarkdownText`)

Oltre a titoli, elenchi, grassetto, corsivo, link e citazioni ora capisce:

| Blocco | Come si scrive | Come appare |
|---|---|---|
| Tabella | righe che cominciano con `|`; la riga `|---|` dopo la prima rende la prima un'intestazione | colonne allineate, intestazione in grassetto su fondo leggero, linee sottili. Se è più larga dello schermo si scorre di lato |
| Codice | blocchi tra ```` ``` ```` | carattere a spaziatura fissa su fondo leggero, scorrimento di lato |
| Linea | `---`, `***`, `___` | separatore orizzontale |

- **Le tabelle** sono costruite **una colonna alla volta** (una `Column` di celle per ogni colonna, larga quanto la
  cella più lunga, con `IntrinsicSize.Max`). Così le colonne restano allineate senza misurare il testo. Le celle
  stanno su una riga: un numero o un importo non va mai a capo a metà.
- **Il parametro `body`** sceglie lo stile del testo: la chat usa `bodyLarge`, le Ricerche restano su
  `bodyMedium`.
- **Un blocco di codice non chiuso** viene mostrato lo stesso.

### `ui/screens/ChatScreen.kt`

Le risposte di Alfred e degli esperti passano da `MarkdownText` (accento arancione). I **tuoi** messaggi restano
testo semplice: un `*` o una `|` scritti da te non cambiano aspetto.

## Verifica

Il progetto Android non ha test automatici: la compilazione la verifica la CI. Da provare sul telefono: una
risposta del Business con le tabelle dei mesi e delle metriche, e una della Nutrizionista con i valori.

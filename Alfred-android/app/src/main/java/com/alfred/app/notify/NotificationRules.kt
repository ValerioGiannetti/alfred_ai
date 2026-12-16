package com.alfred.app.notify

/**
 * Riconoscimento delle notifiche delle altre app, tutto sul telefono (backend: app_notifications.py).
 * Al server arriva solo il risultato: stato del pacco, importo ed esercente, oppure il messaggio che contiene un
 * impegno. I codici di verifica non escono mai.
 */
object NotificationRules {
    const val IGNORE = "ignore"
    const val PACKAGE = "package"
    const val EXPENSE = "expense"
    const val MESSAGE = "message"
    val CATEGORIES = listOf(IGNORE, PACKAGE, EXPENSE, MESSAGE)
    fun label(c: String) = when (c) {
        PACKAGE -> "Pacchi"; EXPENSE -> "Spese"; MESSAGE -> "Messaggi"; else -> "Ignora"
    }

    private val otp = Regex(
        "\\b(codice|code|otp|password|pin|verifica|verification)\\b.{0,40}\\b\\d{4,8}\\b|" +
            "\\b\\d{4,8}\\b.{0,40}\\b(codice|code|otp|verifica)\\b",
        setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL))

    fun isOtp(text: String) = otp.containsMatchIn(text)

    // ---------- pacchi: l'ordine conta (il più avanti vince)
    private val statuses = listOf(
        "delivered" to Regex("\\bconsegnat[oaie]\\b|\\bdelivered\\b|\\bè stato consegnato\\b", RegexOption.IGNORE_CASE),
        "problem" to Regex("\\bmancata consegna\\b|\\btentativo di consegna\\b|\\bnon (?:è stato possibile|siamo riusciti)\\b|" +
            "\\bin ritardo\\b|\\bproblema\\b", RegexOption.IGNORE_CASE),
        "pickup" to Regex("\\bin giacenza\\b|\\bda ritirare\\b|\\bpronto per il ritiro\\b|\\blocker\\b|\\bpunto di ritiro\\b",
            RegexOption.IGNORE_CASE),
        "out_for_delivery" to Regex("\\bin consegna\\b|\\barriva oggi\\b|\\bin arrivo oggi\\b|\\bout for delivery\\b|" +
            "\\bcorriere (?:è )?in arrivo\\b", RegexOption.IGNORE_CASE),
        "transit" to Regex("\\bin transito\\b|\\bin viaggio\\b|\\bin arrivo\\b|\\barriva domani\\b|\\bin lavorazione\\b",
            RegexOption.IGNORE_CASE),
        "shipped" to Regex("\\bspedit[oaie]\\b|\\bshipped\\b|\\baffidato al corriere\\b|\\bè partito\\b", RegexOption.IGNORE_CASE),
    )
    private val tracking = Regex("\\b([A-Z]{2}\\d{9}[A-Z]{2}|\\d{12,22}|[A-Z0-9]{10,18})\\b")

    data class Package(val status: String, val title: String, val tracking: String?)

    fun parsePackage(title: String, text: String): Package? {
        val all = "$title $text"
        val st = statuses.firstOrNull { it.second.containsMatchIn(all) }?.first ?: return null
        val code = tracking.find(all)?.value?.takeIf { it.any(Char::isDigit) }
        return Package(st, title.take(160), code)
    }

    // ---------- spese: importo ed esercente, mai il saldo
    private val spend = Regex("\\b(pagamento|pagato|addebit\\w*|acquisto|speso|spesa|transazione|prelievo|autorizzat\\w*|" +
        "payment|purchase)\\b", RegexOption.IGNORE_CASE)
    private val amount = Regex("(?:€|EUR)\\s?(\\d{1,3}(?:[.\\s]\\d{3})*(?:,\\d{2})|\\d+(?:[.,]\\d{2})?)|" +
        "(\\d{1,3}(?:[.\\s]\\d{3})*(?:,\\d{2})|\\d+(?:[.,]\\d{2})?)\\s?(?:€|EUR|euro)", RegexOption.IGNORE_CASE)
    private val merchant = Regex("\\b(?:presso|da|at|c/o|su)\\s+([A-Za-z0-9&'.\\- ]{2,40}?)(?=[,.;:!]|\\s+(?:il|del|per|di|con|alle|carta)\\b|$)",
        RegexOption.IGNORE_CASE)

    data class Expense(val amount: String, val currency: String, val merchant: String?)

    fun parseExpense(title: String, text: String): Expense? {
        val all = "$title $text"
        if (!spend.containsMatchIn(all)) return null      // un avviso di saldo o pubblicità: niente
        val m = amount.find(all) ?: return null
        val raw = (m.groupValues[1].ifEmpty { m.groupValues[2] })
        // 1.234,56 → 1234.56 ; 12,50 → 12.50 ; 12.50 → 12.50
        val norm = if (raw.contains(',')) raw.replace(".", "").replace(" ", "").replace(',', '.') else raw.replace(" ", "")
        val value = norm.toDoubleOrNull() ?: return null
        return Expense("%.2f".format(java.util.Locale.ROOT, value), "EUR", merchant.find(all)?.groupValues?.get(1)?.trim())
    }

    // ---------- messaggi: solo quelli con un giorno, un'ora o una richiesta
    private val commitment = Regex(
        "\\b(oggi|domani|dopodomani|stasera|stamattina|stanotte|lunedì|martedì|mercoledì|giovedì|venerdì|sabato|domenica|" +
            "settimana prossima|ricordati|ricordami|non dimenticare|appuntamento|ci vediamo|riunione|cena|pranzo|" +
            "visita|alle \\d{1,2}|\\d{1,2}[:.]\\d{2}|\\d{1,2}/\\d{1,2})\\b",
        RegexOption.IGNORE_CASE)

    fun isCommitment(text: String) = commitment.containsMatchIn(text)
}

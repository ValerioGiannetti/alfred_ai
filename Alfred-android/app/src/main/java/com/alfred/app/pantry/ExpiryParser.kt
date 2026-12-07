package com.alfred.app.pantry

import java.time.LocalDate
import java.time.YearMonth

/**
 * Scadenze lette dalla fotocamera, tutto sul telefono.
 *  - [fromText]: testo riconosciuto (OCR) di "da consumarsi entro 12/12/2026", "TMC 03/2027", "EXP 15 DIC 26"…
 *  - [fromGs1]: codici 2D GS1 (DataMatrix / QR GS1 Digital Link) che contengono la scadenza (AI 17 o 15).
 * Tra più date sceglie quella vicina a una parola chiave (scad., entro, TMC, EXP…); altrimenti la più lontana
 * (la data di produzione viene prima della scadenza).
 */
object ExpiryParser {

    data class Found(val date: LocalDate, val monthOnly: Boolean, val nearKeyword: Boolean)

    private val KEYWORDS = Regex(
        """SCAD|ENTRO|CONSUM|TMC|PREFERIBILMENTE|EXP|BEST|\bBB\b|USE BY|MHD|DLC|DDM|CADUC|VAL\.?""",
    )
    private val MONTHS = mapOf(
        "GEN" to 1, "JAN" to 1, "FEB" to 2, "MAR" to 3, "APR" to 4, "MAG" to 5, "MAY" to 5, "GIU" to 6, "JUN" to 6,
        "LUG" to 7, "JUL" to 7, "AGO" to 8, "AUG" to 8, "SET" to 9, "SEP" to 9, "OTT" to 10, "OCT" to 10,
        "NOV" to 11, "DIC" to 12, "DEC" to 12,
    )
    private const val MON = "(GEN|GENN|JAN|FEB|MAR|APR|MAG|MAY|GIU|JUN|LUG|JUL|AGO|AUG|SET|SETT|SEP|SEPT|OTT|OCT|NOV|DIC|DEC)[A-Z]*\\.?"

    private val DMY = Regex("""(?<!\d)(\d{1,2})\s?[./\-]\s?(\d{1,2})\s?[./\-]\s?(\d{4}|\d{2})(?!\d)""")
    private val D_MON_Y = Regex("""(?<!\d)(\d{1,2})\s?$MON\s?(\d{4}|\d{2})(?!\d)""")
    private val MY = Regex("""(?<![\d./\-])(\d{1,2})\s?[./\-\s]\s?(\d{4})(?![\d./\-])""")
    private val DM = Regex("""(?<![\d./\-])(\d{1,2})\s?[./\-]\s?(\d{1,2})(?![\d./\-])""")
    private val MON_Y = Regex("""(?<![A-Z])$MON\s?(\d{4}|\d{2})(?!\d)""")

    fun fromText(raw: String, today: LocalDate = LocalDate.now()): Found? {
        val text = clean(raw)
        val found = mutableListOf<Pair<Int, Found>>() // posizione nel testo, data
        fun add(pos: Int, d: LocalDate?, monthOnly: Boolean) {
            if (d == null || d.isBefore(today.minusDays(60)) || d.isAfter(today.plusYears(6))) return
            val before = text.substring(maxOf(0, pos - 40), pos)
            found += pos to Found(d, monthOnly, KEYWORDS.containsMatchIn(before))
        }
        val taken = mutableListOf<IntRange>()
        DMY.findAll(text).forEach { m ->
            val (d, mo, y) = m.destructured
            add(m.range.first, date(y, mo.toInt(), d.toInt()), false); taken += m.range
        }
        D_MON_Y.findAll(text).forEach { m ->
            add(m.range.first, date(m.groupValues[3], month(m.groupValues[2]), m.groupValues[1].toInt()), false)
            taken += m.range
        }
        MY.findAll(text).filter { r -> taken.none { it.contains(r.range.first) } }.forEach { m ->
            add(m.range.first, monthEnd(m.groupValues[2], m.groupValues[1].toInt()), true)
        }
        MON_Y.findAll(text).filter { r -> taken.none { it.contains(r.range.first) } }.forEach { m ->
            add(m.range.first, monthEnd(m.groupValues[2], month(m.groupValues[1])), true)
        }
        // giorno/mese senza anno ("entro il 3/12"): solo vicino a una parola chiave, prossima occorrenza
        DM.findAll(text).filter { r -> taken.none { it.contains(r.range.first) } }.forEach { m ->
            val before = text.substring(maxOf(0, m.range.first - 40), m.range.first)
            if (!KEYWORDS.containsMatchIn(before)) return@forEach
            val d = date(today.year.toString(), m.groupValues[2].toInt(), m.groupValues[1].toInt())
            add(m.range.first, if (d != null && d.isBefore(today.minusDays(7))) d.plusYears(1) else d, false)
        }
        if (found.isEmpty()) return null
        val pool = found.map { it.second }.let { all -> all.filter { it.nearKeyword }.ifEmpty { all } }
        // tra le candidate preferisce le date non passate (le altre sono spesso date di produzione)
        return pool.filter { !it.date.isBefore(today) }.ifEmpty { pool }.maxByOrNull { it.date }
    }

    /** GTIN e scadenza da un codice 2D GS1. null se il codice non è GS1. */
    data class Gs1(val gtin: String?, val expiry: LocalDate?)

    fun fromGs1(raw: String): Gs1? {
        val s = raw.trim()
        // GS1 Digital Link: https://qualcosa/01/08001234567890/10/LOTTO/17/271231 oppure ?17=271231
        if (s.startsWith("http", ignoreCase = true)) {
            val path = s.substringAfter("://").substringAfter("/").substringBefore("?")
            val parts = path.split("/").filter { it.isNotEmpty() }
            val ai = mutableMapOf<String, String>()
            var i = parts.indexOf("01")
            if (i < 0) return null
            while (i + 1 < parts.size) { ai[parts[i]] = parts[i + 1]; i += 2 }
            s.substringAfter("?", "").split("&").forEach { kv ->
                val (k, v) = kv.split("=", limit = 2).let { it[0] to it.getOrElse(1) { "" } }
                if (k.isNotEmpty()) ai[k] = v
            }
            return Gs1(ai["01"]?.let(::ean), yymmdd(ai["17"] ?: ai["15"]))
        }
        // Stringa di elementi: "]d2" + 01…17…10…  (separatore GS \u001D) oppure "(01)…(17)…"
        var body = s.removePrefix("]d2").removePrefix("]Q3").removePrefix("]C1")
        if (body.startsWith("(")) {
            val ai = Regex("""\((\d{2,4})\)([^(]*)""").findAll(body).associate { it.groupValues[1] to it.groupValues[2] }
            if ("01" !in ai) return null
            return Gs1(ai["01"]?.let(::ean), yymmdd(ai["17"] ?: ai["15"]))
        }
        if (!body.startsWith("01") && !body.startsWith("\u001D01")) return null
        body = body.removePrefix("\u001D")
        var gtin: String? = null
        var exp: LocalDate? = null
        var p = 0
        val fixed = mapOf("01" to 14, "02" to 14, "11" to 6, "12" to 6, "13" to 6, "15" to 6, "16" to 6, "17" to 6)
        val variable = setOf("10", "21", "22", "240", "241", "30", "37", "90")
        while (p + 2 <= body.length) {
            if (body[p] == '\u001D') { p++; continue }
            val code2 = body.substring(p, p + 2)
            val len = fixed[code2]
            if (len != null) {
                val v = body.substring(p + 2, minOf(body.length, p + 2 + len))
                when (code2) { "01" -> gtin = ean(v); "17" -> exp = yymmdd(v); "15" -> if (exp == null) exp = yymmdd(v) }
                p += 2 + len
                continue
            }
            val code = listOf(3, 2).map { body.substring(p, minOf(body.length, p + it)) }.firstOrNull { it in variable }
                ?: break
            val end = body.indexOf('\u001D', p).let { if (it < 0) body.length else it }
            p = end
        }
        return if (gtin == null) null else Gs1(gtin, exp)
    }

    // ---------------------------------------------------------------- helper
    private fun clean(raw: String): String {
        var t = raw.uppercase().replace('\n', ' ')
        // errori tipici dell'OCR dentro i numeri: O→0, I/L→1 (solo se stretti tra cifre o separatori)
        t = Regex("""(?<=[\d./\-])[OIL](?=[\d./\-])""").replace(t) { if (it.value == "O") "0" else "1" }
        return t
    }

    private fun year(y: String): Int = if (y.length == 2) 2000 + y.toInt() else y.toInt()

    private fun month(name: String): Int = MONTHS[name.take(3)] ?: 0

    private fun date(y: String, m: Int, d: Int): LocalDate? =
        runCatching { LocalDate.of(year(y), m, d) }.getOrNull()

    private fun monthEnd(y: String, m: Int): LocalDate? =
        runCatching { YearMonth.of(year(y), m).atEndOfMonth() }.getOrNull()

    private fun yymmdd(v: String?): LocalDate? {
        if (v == null || !Regex("""\d{6}""").matches(v)) return null
        val y = 2000 + v.substring(0, 2).toInt()
        val m = v.substring(2, 4).toInt()
        val d = v.substring(4, 6).toInt()
        return runCatching { if (d == 0) YearMonth.of(y, m).atEndOfMonth() else LocalDate.of(y, m, d) }.getOrNull()
    }

    /** GTIN-14 con zero iniziale → EAN-13 (come stampato sotto il codice a barre). */
    private fun ean(gtin: String): String = gtin.filter(Char::isDigit).let { if (it.length == 14 && it.startsWith("0")) it.drop(1) else it }
}

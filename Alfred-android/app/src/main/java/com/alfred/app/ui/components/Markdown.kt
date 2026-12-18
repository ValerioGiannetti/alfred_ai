package com.alfred.app.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.BaselineShift
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/**
 * Markdown essenziale per le risposte e i rapporti di Alfred: titoli (#, ##, ###), paragrafi, elenchi (-, *, 1.),
 * **grassetto**, *corsivo*, [link](https://…) cliccabili, citazioni [3] in piccolo, **tabelle** con le barre |
 * (intestazione in grassetto, scorrimento orizzontale se larghe), blocchi ``` di codice e linee ---.
 * Non è un renderer completo: copre quello che scrivono Alfred e gli esperti. Usato in chat e nelle Ricerche.
 */
@Composable
fun MarkdownText(
    markdown: String, modifier: Modifier = Modifier, accent: Color = MaterialTheme.colorScheme.primary,
    body: androidx.compose.ui.text.TextStyle = MaterialTheme.typography.bodyMedium,
) {
    val blocks = remember(markdown) { parseBlocks(markdown) }
    Column(modifier, verticalArrangement = Arrangement.spacedBy(6.dp)) {
        blocks.forEach { b ->
            when (b) {
                is Block.Heading -> Text(
                    inline(b.text, accent),
                    style = when (b.level) {
                        1 -> MaterialTheme.typography.titleLarge
                        2 -> MaterialTheme.typography.titleMedium
                        else -> MaterialTheme.typography.titleSmall
                    },
                    fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.padding(top = if (b.level == 1) 0.dp else 8.dp),
                )
                is Block.Bullet -> Row(Modifier.padding(start = (b.indent * 12).dp)) {
                    Text(b.marker, style = body, modifier = Modifier.width(22.dp))
                    Text(inline(b.text, accent), style = body)
                }
                is Block.Paragraph -> Text(inline(b.text, accent), style = body)
                is Block.Table -> MdTable(b, accent, body)
                is Block.Code -> Text(
                    b.text, style = body.copy(fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace,
                        fontSize = 13.sp),
                    modifier = Modifier.fillMaxWidth()
                        .background(MaterialTheme.colorScheme.onSurface.copy(alpha = .06f), RoundedCornerShape(6.dp))
                        .horizontalScroll(rememberScrollState()).padding(8.dp),
                    softWrap = false,
                )
                Block.Rule -> androidx.compose.material3.HorizontalDivider(Modifier.padding(vertical = 4.dp))
            }
        }
    }
}

private sealed interface Block {
    data class Heading(val level: Int, val text: String) : Block
    data class Bullet(val marker: String, val text: String, val indent: Int) : Block
    data class Paragraph(val text: String) : Block
    /** [header] = la prima riga è l'intestazione (c'era la riga |---|). Righe già divise in celle. */
    data class Table(val rows: List<List<String>>, val header: Boolean) : Block
    data class Code(val text: String) : Block
    data object Rule : Block
}

/**
 * Tabella: una colonna di celle per ogni colonna del markdown, così le colonne restano allineate senza misurare
 * il testo. Celle su una riga; se la tabella è più larga dello schermo si scorre di lato.
 */
@Composable
private fun MdTable(t: Block.Table, accent: Color, body: androidx.compose.ui.text.TextStyle) {
    val cols = t.rows.maxOf { it.size }
    val line = MaterialTheme.colorScheme.onSurface.copy(alpha = .12f)
    Row(
        Modifier.horizontalScroll(rememberScrollState()).height(IntrinsicSize.Min)
            .border(1.dp, line, RoundedCornerShape(6.dp)).clip(RoundedCornerShape(6.dp)),
    ) {
        for (c in 0 until cols) {
            Column(Modifier.width(IntrinsicSize.Max)) {
                t.rows.forEachIndexed { r, row ->
                    val head = t.header && r == 0
                    Text(
                        inline(row.getOrElse(c) { "" }, accent),
                        style = body.copy(fontSize = (body.fontSize.value - 1).sp),
                        fontWeight = if (head) FontWeight.SemiBold else null,
                        softWrap = false, maxLines = 1,
                        modifier = Modifier.fillMaxWidth()
                            .background(if (head) line else Color.Transparent)
                            .padding(horizontal = 10.dp, vertical = 6.dp),
                    )
                    if (r < t.rows.lastIndex) Box(Modifier.fillMaxWidth().height(1.dp).background(line))
                }
            }
            if (c < cols - 1) Box(Modifier.width(1.dp).fillMaxHeight().background(line))
        }
    }
}

private val HEADING = Regex("^(#{1,6})\\s+(.*)$")
private val TABLE_SEP = Regex("^\\|?\\s*:?-{2,}:?\\s*(\\|\\s*:?-{2,}:?\\s*)*\\|?$")
private val RULE = Regex("^(-{3,}|\\*{3,}|_{3,})$")

private fun cells(line: String): List<String> =
    line.trim().removePrefix("|").removeSuffix("|").split("|").map { it.trim() }
private val BULLET = Regex("^(\\s*)([-*•]|\\d+[.)])\\s+(.*)$")

private fun parseBlocks(md: String): List<Block> {
    val out = mutableListOf<Block>()
    val para = StringBuilder()
    fun flush() {
        if (para.isNotBlank()) out += Block.Paragraph(para.toString().trim())
        para.clear()
    }
    val table = mutableListOf<List<String>>()
    var header = false
    fun flushTable() {
        if (table.isNotEmpty()) out += Block.Table(table.toList(), header)
        table.clear(); header = false
    }
    var code: StringBuilder? = null
    md.replace("\r", "").lines().forEach { raw ->
        val line = raw.trimEnd()
        // blocchi di codice: tutto com'è fino alla chiusura
        if (line.trimStart().startsWith("```")) {
            if (code == null) { flush(); flushTable(); code = StringBuilder() }
            else { out += Block.Code(code.toString().trimEnd('\n')); code = null }
            return@forEach
        }
        code?.let { it.append(raw).append('\n'); return@forEach }
        // tabelle: righe che cominciano con |; la riga |---| dice che la prima è l'intestazione
        val t = line.trim()
        if (t.startsWith("|") && t.count { it == '|' } >= 2) {
            flush()
            if (TABLE_SEP.matches(t)) { if (table.size == 1) header = true } else table += cells(t)
            return@forEach
        }
        flushTable()
        val h = HEADING.find(line)
        val b = BULLET.find(line)
        when {
            line.isBlank() -> flush()
            RULE.matches(t) -> { flush(); out += Block.Rule }
            h != null -> { flush(); out += Block.Heading(h.groupValues[1].length, h.groupValues[2]) }
            b != null -> {
                flush()
                val m = b.groupValues[2]
                out += Block.Bullet(if (m[0].isDigit()) m else "•", b.groupValues[3], b.groupValues[1].length / 2)
            }
            else -> { if (para.isNotEmpty()) para.append(' '); para.append(line.trim()) }
        }
    }
    flush()
    flushTable()
    code?.let { out += Block.Code(it.toString().trimEnd('\n')) }      // codice non chiuso: si mostra lo stesso
    return out
}

// [testo](https://…) · **grassetto** · *corsivo* · [3] o [1, 4]
private val INLINE = Regex("""\[([^\]]+)]\((https?://[^)\s]+)\)|\*\*(.+?)\*\*|(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?!\w)|\[(\d+(?:\s*,\s*\d+)*)]""")

private fun inline(text: String, accent: Color): AnnotatedString = buildAnnotatedString {
    var last = 0
    for (m in INLINE.findAll(text)) {
        append(text.substring(last, m.range.first))
        val g = m.groupValues
        when {
            g[1].isNotEmpty() -> withLink(
                LinkAnnotation.Url(g[2], TextLinkStyles(SpanStyle(color = accent)))
            ) { append(g[1]) }
            g[3].isNotEmpty() -> withStyle(SpanStyle(fontWeight = FontWeight.SemiBold)) { append(g[3]) }
            g[4].isNotEmpty() -> withStyle(SpanStyle(fontStyle = androidx.compose.ui.text.font.FontStyle.Italic)) {
                append(g[4])
            }
            g[5].isNotEmpty() -> withStyle(
                SpanStyle(color = accent, fontSize = 11.sp, baselineShift = BaselineShift(0.25f))
            ) { append("[${g[5].replace(" ", "")}]") }
        }
        last = m.range.last + 1
    }
    append(text.substring(last))
}

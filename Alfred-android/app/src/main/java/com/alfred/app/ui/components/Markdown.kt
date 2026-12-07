package com.alfred.app.ui.components

import androidx.compose.foundation.layout.Arrangement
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
 * Markdown essenziale per i rapporti di Alfred: titoli (#, ##, ###), paragrafi, elenchi (-, *, 1.), **grassetto**,
 * *corsivo*, [link](https://…) cliccabili e citazioni [3] in piccolo, colorate. Non è un renderer completo:
 * copre quello che scrive il ricercatore.
 */
@Composable
fun MarkdownText(markdown: String, modifier: Modifier = Modifier, accent: Color = MaterialTheme.colorScheme.primary) {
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
                    Text(b.marker, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.width(22.dp))
                    Text(inline(b.text, accent), style = MaterialTheme.typography.bodyMedium)
                }
                is Block.Paragraph -> Text(inline(b.text, accent), style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

private sealed interface Block {
    data class Heading(val level: Int, val text: String) : Block
    data class Bullet(val marker: String, val text: String, val indent: Int) : Block
    data class Paragraph(val text: String) : Block
}

private val HEADING = Regex("^(#{1,6})\\s+(.*)$")
private val BULLET = Regex("^(\\s*)([-*•]|\\d+[.)])\\s+(.*)$")

private fun parseBlocks(md: String): List<Block> {
    val out = mutableListOf<Block>()
    val para = StringBuilder()
    fun flush() {
        if (para.isNotBlank()) out += Block.Paragraph(para.toString().trim())
        para.clear()
    }
    md.replace("\r", "").lines().forEach { raw ->
        val line = raw.trimEnd()
        val h = HEADING.find(line)
        val b = BULLET.find(line)
        when {
            line.isBlank() -> flush()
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

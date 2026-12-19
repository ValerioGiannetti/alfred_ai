package com.alfred.app.ui.components

import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Bookmark
import androidx.compose.material.icons.outlined.ExpandLess
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.alfred.app.net.ThreadItem
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.TextSecondary

/**
 * «Riprendi da dove eri rimasto» (backend threads.py): i discorsi lasciati a metà, in cima alla chat.
 * Tocco su un filo → «Riprendiamo: …» in chat (Alfred ha la nota nel contesto). Menu: Fatto / Non mi interessa.
 * Si può ridurre a una riga; resta ridotta finché non la si riapre.
 */
@Composable
fun ResumeCard(
    threads: List<ThreadItem>,
    onResume: (ThreadItem) -> Unit,
    onClose: (ThreadItem, String) -> Unit,
    modifier: Modifier = Modifier,
) {
    if (threads.isEmpty()) return
    var expanded by rememberSaveable { mutableStateOf(true) }
    Card(
        modifier.fillMaxWidth().animateContentSize(),
        shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(containerColor = Color.White),
        elevation = CardDefaults.cardElevation(1.dp),
    ) {
        Row(
            Modifier.fillMaxWidth().clickable { expanded = !expanded }.padding(start = 12.dp, end = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(Icons.Outlined.Bookmark, null, tint = Orange, modifier = Modifier.size(18.dp))
            Text(
                if (expanded) "Riprendi da dove eri rimasto" else "Riprendi: ${threads.first().title}" +
                    if (threads.size > 1) " e altri ${threads.size - 1}" else "",
                style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold,
                maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f).padding(start = 8.dp, top = 10.dp, bottom = 10.dp),
            )
            IconButton(onClick = { expanded = !expanded }) {
                Icon(if (expanded) Icons.Outlined.ExpandLess else Icons.Outlined.ExpandMore,
                    if (expanded) "Riduci" else "Mostra", tint = TextSecondary)
            }
        }
        if (expanded) threads.take(3).forEachIndexed { i, t ->
            if (i > 0) HorizontalDivider(Modifier.padding(horizontal = 12.dp))
            ThreadRow(t, onResume = { onResume(t) }, onClose = { op -> onClose(t, op) })
        }
    }
}

@Composable
private fun ThreadRow(t: ThreadItem, onResume: () -> Unit, onClose: (String) -> Unit) {
    var menu by rememberSaveable(t.id) { mutableStateOf(false) }
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onResume).padding(start = 12.dp, top = 6.dp, bottom = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(t.title, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(t.note, style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text("${areaLabel(t.area)} · ${ago(t.updated)} · tocca per riprendere",
                style = MaterialTheme.typography.labelSmall, color = OrangeDark, modifier = Modifier.padding(top = 2.dp))
        }
        Box {
            IconButton(onClick = { menu = true }) { Icon(Icons.Outlined.MoreVert, "Opzioni", tint = TextSecondary) }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                DropdownMenuItem(text = { Text("Fatto") }, onClick = { menu = false; onClose("done") })
                DropdownMenuItem(text = { Text("Non mi interessa più") }, onClick = { menu = false; onClose("dismiss") })
            }
        }
    }
}

private fun areaLabel(a: String) = when (a) {
    "studio" -> "Studio"
    "obiettivo" -> "Obiettivo"
    "progetto" -> "Progetto"
    "business" -> "Business"
    "ricerca" -> "Ricerca"
    "casa" -> "Casa"
    "viaggio" -> "Viaggio"
    else -> "Discorso"
}

private fun ago(ms: Long): String {
    val m = ((System.currentTimeMillis() - ms) / 60000).coerceAtLeast(0)
    return when {
        m < 60 -> "poco fa"
        m < 24 * 60 -> "${m / 60} ore fa"
        m < 48 * 60 -> "ieri"
        else -> "${m / (24 * 60)} giorni fa"
    }
}

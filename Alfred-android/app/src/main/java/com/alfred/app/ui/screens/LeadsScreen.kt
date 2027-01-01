package com.alfred.app.ui.screens

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.Language
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Storefront
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.net.LeadItem
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.TextSecondary

private val STATUS = listOf(
    "nuovo" to "Nuovi", "da_contattare" to "Da contattare", "contattato" to "Contattati",
    "risposto" to "Hanno risposto", "cliente" to "Clienti", "scartato" to "Scartati",
)
private val STATUS_ONE = mapOf(
    "nuovo" to "nuovo", "da_contattare" to "da contattare", "contattato" to "contattato",
    "risposto" to "ha risposto", "cliente" to "cliente", "scartato" to "scartato",
)

/**
 * Clienti potenziali (backend leads.py): trovati da Alfred su Google con il punteggio di quanto hanno bisogno di
 * quello che vendi. Da qui li chiami, apri il sito, chiedi ad Alfred il messaggio, cambi lo stato.
 */
@Composable
fun LeadsScreen(vm: MainViewModel, padding: PaddingValues, onAskAlfred: (String) -> Unit) {
    val leads by vm.leads.collectAsStateWithLifecycle()
    var filter by remember { mutableStateOf<String?>(null) }
    var confirmBlock by remember { mutableStateOf<LeadItem?>(null) }
    val context = LocalContext.current
    LaunchedEffect(Unit) { vm.requestLeads() }

    Box(Modifier.fillMaxSize().padding(padding)) {
        val all = leads
        Column(Modifier.fillMaxSize()) {
            Row(
                Modifier.horizontalScroll(rememberScrollState()).padding(horizontal = 12.dp, vertical = 8.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                FilterChip(selected = filter == null, onClick = { filter = null },
                    label = { Text("Tutti" + (all?.let { " (${it.size})" } ?: "")) })
                STATUS.forEach { (k, label) ->
                    val n = all?.count { it.status == k } ?: 0
                    if (n > 0 || filter == k) {
                        FilterChip(selected = filter == k, onClick = { filter = if (filter == k) null else k },
                            label = { Text("$label ($n)") })
                    }
                }
            }
            when {
                all == null -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = Orange)
                }
                all.isEmpty() -> Column(
                    Modifier.fillMaxSize().padding(32.dp),
                    verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Icon(Icons.Outlined.Storefront, null, tint = Orange, modifier = Modifier.size(56.dp))
                    Spacer(Modifier.size(12.dp))
                    Text("Nessun cliente potenziale", style = MaterialTheme.typography.titleMedium)
                    Text("Chiedi ad Alfred, per esempio: «trovami ristoranti a Roma Nord a cui proporre le " +
                        "prenotazioni online».", color = TextSecondary, modifier = Modifier.padding(top = 6.dp))
                }
                else -> LazyColumn(
                    Modifier.fillMaxSize(),
                    contentPadding = PaddingValues(start = 12.dp, end = 12.dp, bottom = 96.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    items(all.filter { filter == null || it.status == filter }, key = { it.id }) { l ->
                        LeadCard(
                            l,
                            onCall = {
                                runCatching { context.startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:${l.phone}"))) }
                            },
                            onSite = {
                                runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(l.website))) }
                            },
                            onMessage = { onAskAlfred("Aiutami a contattare il lead n° ${l.id} (${l.name})") },
                            onStatus = { s -> vm.leadOp(l.id, "status", s) },
                            onBlock = { confirmBlock = l },
                            onDelete = { vm.leadOp(l.id, "delete") },
                        )
                    }
                }
            }
        }
        ExtendedFloatingActionButton(
            onClick = { onAskAlfred("Trovami clienti: ") }, containerColor = Orange, contentColor = Color.White,
            icon = { Icon(Icons.Outlined.Add, null) }, text = { Text("Trova clienti") },
            modifier = Modifier.align(Alignment.BottomEnd).padding(16.dp),
        )
    }
    confirmBlock?.let { l ->
        AlertDialog(
            onDismissRequest = { confirmBlock = null },
            title = { Text("Non contattare più?") },
            text = { Text("${l.name} finisce nella lista «non contattare»: Alfred non lo proporrà più, anche se " +
                "ricompare in una ricerca.") },
            confirmButton = {
                TextButton(onClick = { vm.leadOp(l.id, "block"); confirmBlock = null }) {
                    Text("Non contattare", color = Danger)
                }
            },
            dismissButton = { TextButton(onClick = { confirmBlock = null }) { Text("Annulla") } },
        )
    }
}

@Composable
private fun LeadCard(
    l: LeadItem, onCall: () -> Unit, onSite: () -> Unit, onMessage: () -> Unit,
    onStatus: (String) -> Unit, onBlock: () -> Unit, onDelete: () -> Unit,
) {
    var menu by remember { mutableStateOf(false) }
    Card(
        Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        elevation = CardDefaults.cardElevation(1.dp),
    ) {
        Column(Modifier.padding(start = 14.dp, end = 4.dp, top = 12.dp, bottom = 6.dp)) {
            Row(verticalAlignment = Alignment.Top) {
                Surface(shape = RoundedCornerShape(10.dp), color = if (l.score >= 50) Orange else Color(0xFFEDE7E0)) {
                    Text("${l.score}", color = if (l.score >= 50) Color.White else OrangeDark,
                        fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp))
                }
                Column(Modifier.weight(1f).padding(start = 10.dp)) {
                    Text(l.name, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(listOf(l.category, STATUS_ONE[l.status] ?: l.status,
                        l.reviews?.let { "$it recensioni" }).filter { !it.isNullOrBlank() }.joinToString(" · "),
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                }
                Box {
                    IconButton(onClick = { menu = true }) { Icon(Icons.Outlined.MoreVert, "Opzioni", tint = TextSecondary) }
                    DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                        STATUS.filter { it.first != l.status }.forEach { (k, _) ->
                            DropdownMenuItem(text = { Text("Segna: ${STATUS_ONE[k]}") },
                                onClick = { menu = false; onStatus(k) })
                        }
                        HorizontalDivider()
                        DropdownMenuItem(text = { Text("Non contattare più", color = Danger) },
                            onClick = { menu = false; onBlock() })
                        DropdownMenuItem(text = { Text("Elimina") }, onClick = { menu = false; onDelete() })
                    }
                }
            }
            if (l.reasons.isNotEmpty()) {
                Text(l.reasons.take(3).joinToString(" · "), style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.padding(top = 6.dp, end = 10.dp))
            }
            Text(
                if (l.phone.isNotBlank()) "☎ ${l.phone}" else "☎ numero non su Google",
                style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium,
                color = if (l.phone.isNotBlank()) OrangeDark else TextSecondary,
                modifier = Modifier.padding(top = 4.dp, end = 10.dp)
                    .then(if (l.phone.isNotBlank()) Modifier.clickable(onClick = onCall) else Modifier),
            )
            if (l.address.isNotBlank()) {
                Text(l.address, style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                    maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 2.dp, end = 10.dp))
            }
            l.notes.lines().lastOrNull { it.isNotBlank() }?.let {
                Text("📝 $it", style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 2.dp, end = 10.dp))
            }
            Row(Modifier.padding(top = 2.dp), verticalAlignment = Alignment.CenterVertically) {
                if (l.phone.isNotBlank()) {
                    TextButton(onClick = onCall) {
                        Icon(Icons.Outlined.Call, null, tint = OrangeDark, modifier = Modifier.size(18.dp))
                        Text(" Chiama", color = OrangeDark)
                    }
                }
                if (l.website.isNotBlank()) {
                    TextButton(onClick = onSite) {
                        Icon(Icons.Outlined.Language, null, tint = OrangeDark, modifier = Modifier.size(18.dp))
                        Text(" Sito", color = OrangeDark)
                    }
                }
                TextButton(onClick = onMessage) {
                    Icon(Icons.Outlined.Edit, null, tint = OrangeDark, modifier = Modifier.size(18.dp))
                    Text(" Contatta", color = OrangeDark)
                }
            }
        }
    }
}

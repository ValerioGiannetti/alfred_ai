package com.alfred.app.ui.screens

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.TravelExplore
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.net.ResearchItem
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.components.MarkdownText
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.TextSecondary
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Ricerche approfondite: Alfred lavora qualche minuto in background e torna con un rapporto citato.
 * Si avviano da qui (o chiedendolo in chat / a voce); qui si leggono, si salvano sul server e si eliminano.
 */
@Composable
fun ResearchScreen(vm: MainViewModel, padding: PaddingValues, onAskAlfred: (String) -> Unit) {
    val list by vm.researches.collectAsStateWithLifecycle()
    val open by vm.openResearch.collectAsStateWithLifecycle()
    var newOne by remember { mutableStateOf(false) }
    var confirmDelete by remember { mutableStateOf<ResearchItem?>(null) }

    LaunchedEffect(Unit) { vm.requestResearches() }

    Box(Modifier.fillMaxSize().padding(padding)) {
        val l = list
        when {
            l == null -> CircularProgressIndicator(Modifier.align(Alignment.Center), color = Orange)
            l.isEmpty() -> Column(
                Modifier.fillMaxSize().padding(32.dp),
                verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Icon(Icons.Outlined.TravelExplore, null, tint = Orange, modifier = Modifier.size(56.dp))
                Spacer(Modifier.size(12.dp))
                Text("Nessuna ricerca", style = MaterialTheme.typography.titleMedium)
                Text("Chiedi una ricerca approfondita: Alfred legge decine di pagine e ti scrive un rapporto con le " +
                    "fonti. Puoi chiederla anche a voce.", color = TextSecondary,
                    style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 6.dp))
            }
            else -> LazyColumn(
                Modifier.fillMaxSize(),
                contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 96.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                items(l, key = { it.id }) { r ->
                    ResearchRow(r, onOpen = { vm.showResearch(r.id) }, onDelete = { confirmDelete = r })
                }
            }
        }
        ExtendedFloatingActionButton(
            onClick = { newOne = true }, containerColor = Orange, contentColor = Color.White,
            icon = { Icon(Icons.Outlined.Add, null) }, text = { Text("Nuova ricerca") },
            modifier = Modifier.align(Alignment.BottomEnd).padding(16.dp),
        )
    }

    if (newOne) NewResearchDialog(onDismiss = { newOne = false }, onStart = { text ->
        newOne = false
        onAskAlfred(text)
    })
    open?.let { r ->
        ResearchSheet(r, onDismiss = { vm.closeResearch() }, onSave = { vm.researchOp(r.id, "save") })
    }
    confirmDelete?.let { r ->
        AlertDialog(
            onDismissRequest = { confirmDelete = null },
            title = { Text("Eliminare la ricerca?") },
            text = { Text("Si toglie dall'app. Il file sul server, se l'hai salvato, resta.") },
            confirmButton = {
                TextButton(onClick = { vm.researchOp(r.id, "delete"); confirmDelete = null }) {
                    Text("Elimina", color = Danger)
                }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = null }) { Text("Annulla") } },
        )
    }
}

private val DATE = SimpleDateFormat("d MMM, HH:mm", Locale.ITALIAN)

@Composable
private fun ResearchRow(r: ResearchItem, onOpen: () -> Unit, onDelete: () -> Unit) {
    val running = r.status == "queued" || r.status == "running"
    Card(
        Modifier.fillMaxWidth().clickable(enabled = r.status == "done", onClick = onOpen),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        elevation = CardDefaults.cardElevation(1.dp),
    ) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.Top) {
                Column(Modifier.weight(1f)) {
                    Text(r.title ?: r.question, style = MaterialTheme.typography.titleSmall,
                        fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(
                        listOfNotNull(DATE.format(Date(r.created)), r.depth, if (r.deepWeb) "deep web" else null,
                            if (r.sources > 0) "${r.sources} fonti" else null).joinToString(" · "),
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                    )
                }
                if (!running) IconButton(onClick = onDelete) {
                    Icon(Icons.Outlined.DeleteOutline, "Elimina", tint = TextSecondary)
                }
            }
            when {
                running -> {
                    LinearProgressIndicator(Modifier.fillMaxWidth().padding(top = 8.dp), color = Orange)
                    Text("Sto lavorando: ${r.phase ?: "in coda"}…", style = MaterialTheme.typography.bodySmall,
                        color = TextSecondary, modifier = Modifier.padding(top = 4.dp))
                }
                r.status == "failed" -> Row(Modifier.padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Outlined.ErrorOutline, null, tint = Danger, modifier = Modifier.size(16.dp))
                    Text(r.error ?: "Non riuscita", style = MaterialTheme.typography.bodySmall, color = Danger,
                        modifier = Modifier.padding(start = 6.dp))
                }
                else -> {
                    r.summary?.let {
                        Text(it, style = MaterialTheme.typography.bodyMedium, maxLines = 3,
                            overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 6.dp))
                    }
                    r.filePath?.let { FileLine(it) }
                }
            }
        }
    }
}

@Composable
private fun FileLine(path: String) {
    val clipboard = LocalClipboardManager.current
    Row(
        Modifier.fillMaxWidth().padding(top = 6.dp).clickable { clipboard.setText(AnnotatedString(path)) },
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(Icons.Outlined.Folder, null, tint = TextSecondary, modifier = Modifier.size(15.dp))
        Text(path, style = MaterialTheme.typography.bodySmall, color = TextSecondary, fontFamily = FontFamily.Monospace,
            maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(start = 6.dp).weight(1f))
        Icon(Icons.Outlined.ContentCopy, "Copia il percorso", tint = TextSecondary, modifier = Modifier.size(15.dp))
    }
}

@Composable
private fun NewResearchDialog(onDismiss: () -> Unit, onStart: (String) -> Unit) {
    var topic by remember { mutableStateOf("") }
    var depth by remember { mutableStateOf("normale") }
    var save by remember { mutableStateOf(false) }
    var deep by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Nuova ricerca approfondita") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedTextField(
                    value = topic, onValueChange = { topic = it.take(500) }, minLines = 2,
                    placeholder = { Text("Cosa vuoi sapere? Più dettagli dai, meglio cerca") },
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("rapida", "normale", "approfondita").forEach { d ->
                        FilterChip(selected = depth == d, onClick = { depth = d }, label = { Text(d) })
                    }
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Ricerca deep web")
                        Text("Anche banche dati (studi scientifici, PubMed, leggi) e siti esplorati a fondo",
                            style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                    }
                    Switch(checked = deep, onCheckedChange = { deep = it })
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Salva il file sul server", Modifier.weight(1f))
                    Switch(checked = save, onCheckedChange = { save = it })
                }
            }
        },
        confirmButton = {
            TextButton(enabled = topic.isNotBlank(), onClick = {
                val how = when (depth) { "rapida" -> "rapida"; "approfondita" -> "molto approfondita"; else -> "approfondita" }
                val where = if (deep) " nel deep web (banche dati e siti esplorati)" else ""
                onStart("Fai una ricerca $how$where su: ${topic.trim()}" +
                    if (save) ". Salvala come file sul server." else "")
            }) { Text("Avvia") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Annulla") } },
    )
}

/** Il rapporto completo, con le fonti cliccabili e i pulsanti per salvarlo sul server o copiarlo. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ResearchSheet(r: ResearchItem, onDismiss: () -> Unit, onSave: () -> Unit) {
    val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val clipboard = LocalClipboardManager.current
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = sheet, containerColor = Color.White) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp).navigationBarsPadding().padding(bottom = 24.dp),
        ) {
            if (r.deepWeb) Text("Ricerca deep web: banche dati, studi e siti esplorati",
                style = MaterialTheme.typography.labelMedium, color = OrangeDark, modifier = Modifier.padding(bottom = 6.dp))
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(bottom = 12.dp)) {
                if (r.filePath == null) OutlinedButton(onClick = onSave) { Text("Salva sul server") }
                else Box(Modifier.weight(1f)) { FileLine(r.filePath) }
                if (r.filePath == null) Spacer(Modifier.weight(1f))
                Spacer(Modifier.width(8.dp))
                TextButton(onClick = { clipboard.setText(AnnotatedString(r.report.orEmpty())) }) { Text("Copia") }
            }
            HorizontalDivider(Modifier.padding(bottom = 12.dp))
            MarkdownText(r.report ?: "Rapporto non disponibile.", accent = OrangeDark)
            Text("Domanda: ${r.question}", style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                modifier = Modifier.padding(top = 16.dp))
            Text("Per approfondire un punto, chiedi in chat: il rapporto è nella conversazione.",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        }
    }
}

package com.alfred.app.ui.screens

import android.app.Activity
import android.content.pm.PackageManager
import android.provider.MediaStore
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.ContextCompat
import coil.compose.AsyncImage
import com.alfred.app.data.PhoneCleanup
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.TextSecondary
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Impostazioni → Pulizia del telefono. L'analisi gira sul telefono; si sceglie cosa togliere e Android lo sposta
 * nel suo cestino (30 giorni) dopo la sua conferma. Nessun file va al server.
 */
@Composable
fun PhoneCleanupPanel(onClose: () -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var progress by remember { mutableStateOf<String?>(null) }
    var report by remember { mutableStateOf<PhoneCleanup.Report?>(null) }
    var note by remember { mutableStateOf<String?>(null) }
    val selected = remember { mutableStateListOf<android.net.Uri>() }
    var pending by remember { mutableStateOf<List<android.net.Uri>>(emptyList()) }

    fun startScan() {
        progress = "Inizio…"
        note = null
        scope.launch {
            val r = PhoneCleanup.scan(ctx) { progress = it }
            report = r
            selected.clear()
            selected += r.items.filter { it.kind.preselect }.map { it.uri }
            progress = null
        }
    }

    val askPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { res ->
        if (res.values.any { it }) startScan() else note = "Senza il permesso per foto e video non posso analizzare."
    }
    val trash = rememberLauncherForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) { res ->
        if (res.resultCode == Activity.RESULT_OK) {
            val gone = pending.toSet()
            report = report?.let { r -> r.copy(items = r.items.filter { it.uri !in gone }) }
            selected.removeAll(gone)
            note = "Spostati nel cestino del telefono: li ritrovi lì (app Galleria/File → Cestino) per 30 giorni."
        }
        pending = emptyList()
    }

    fun scanWithPermission() {
        val perms = PhoneCleanup.permissions()
        if (perms.all { ContextCompat.checkSelfPermission(ctx, it) == PackageManager.PERMISSION_GRANTED }) startScan()
        else askPermission.launch(perms)
    }

    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        androidx.compose.material3.Surface(Modifier.fillMaxSize()) {
            Column(Modifier.fillMaxSize().padding(16.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Pulizia del telefono", style = MaterialTheme.typography.titleLarge, modifier = Modifier.weight(1f))
                    TextButton(onClick = onClose) { Text("Chiudi") }
                }
                Text("Doppioni, foto quasi uguali, video grandi e download vecchi. L'analisi resta sul telefono.",
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                Spacer(Modifier.height(12.dp))
                val r = report
                when {
                    progress != null -> Row(verticalAlignment = Alignment.CenterVertically) {
                        CircularProgressIndicator(color = Orange, modifier = Modifier.size(22.dp), strokeWidth = 2.dp)
                        Spacer(Modifier.width(10.dp)); Text(progress ?: "")
                    }
                    r == null -> Button(onClick = { scanWithPermission() },
                        colors = ButtonDefaults.buttonColors(containerColor = Orange)) { Text("Analizza il telefono") }
                    else -> {
                        Text(if (r.items.isEmpty()) "Telefono in ordine: niente da togliere (${r.scanned} file guardati)."
                            else "Trovate ${r.items.size} voci, ${PhoneCleanup.human(r.bytes)} in tutto " +
                                "(${r.scanned} foto e video guardati).", fontWeight = FontWeight.Medium)
                        if (r.limited) Text("Da Android 13 le app non vedono i download delle altre app: controllo solo " +
                            "foto e video.", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                    }
                }
                note?.let { Text(it, color = Orange, style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.padding(top = 6.dp)) }
                if (r != null && r.items.isNotEmpty()) {
                    LazyColumn(Modifier.weight(1f).padding(top = 8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        PhoneCleanup.Kind.entries.forEach { kind ->
                            val list = r.byKind(kind)
                            if (list.isEmpty()) return@forEach
                            item(key = kind.name) {
                                Row(Modifier.fillMaxWidth().padding(top = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                                    Text("${kind.label} · ${list.size} · ${PhoneCleanup.human(list.sumOf { it.size })}",
                                        fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                                    val all = list.all { it.uri in selected }
                                    TextButton(onClick = {
                                        if (all) selected.removeAll(list.map { it.uri }.toSet())
                                        else list.forEach { if (it.uri !in selected) selected += it.uri }
                                    }) { Text(if (all) "Nessuno" else "Tutti", color = Orange) }
                                }
                            }
                            items(list, key = { it.uri.toString() }) { item -> CleanupRow(item, item.uri in selected) {
                                if (item.uri in selected) selected.remove(item.uri) else selected += item.uri
                            } }
                        }
                    }
                    val chosen = r.items.filter { it.uri in selected }
                    Button(
                        onClick = {
                            if (!PhoneCleanup.canTrash) {
                                note = "Il cestino di sistema c'è da Android 11: su questo telefono cancella dalla Galleria."
                                return@Button
                            }
                            pending = chosen.map { it.uri }
                            val req = MediaStore.createTrashRequest(ctx.contentResolver, pending, true)
                            trash.launch(IntentSenderRequest.Builder(req.intentSender).build())
                        },
                        enabled = chosen.isNotEmpty(), modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
                        colors = ButtonDefaults.buttonColors(containerColor = Orange),
                    ) { Text("Sposta nel cestino ${chosen.size} (${PhoneCleanup.human(chosen.sumOf { it.size })})") }
                    TextButton(onClick = { scanWithPermission() }, modifier = Modifier.align(Alignment.CenterHorizontally)) {
                        Text("Rifai l'analisi")
                    }
                }
            }
        }
    }
}

@Composable
private fun CleanupRow(item: PhoneCleanup.Item, checked: Boolean, onToggle: () -> Unit) {
    val fmt = remember { SimpleDateFormat("dd/MM/yyyy", Locale.ITALY) }
    Row(Modifier.fillMaxWidth().clickable(onClick = onToggle).padding(vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Checkbox(checked = checked, onCheckedChange = { onToggle() },
            colors = CheckboxDefaults.colors(checkedColor = Orange))
        if (item.mime.startsWith("image/") || item.mime.startsWith("video/")) {
            AsyncImage(model = item.uri, contentDescription = null, contentScale = ContentScale.Crop,
                modifier = Modifier.size(48.dp).clip(RoundedCornerShape(8.dp)))
            Spacer(Modifier.width(10.dp))
        }
        Column(Modifier.weight(1f)) {
            Text(item.name, maxLines = 1, style = MaterialTheme.typography.bodyMedium)
            Text("${PhoneCleanup.human(item.size)} · ${fmt.format(Date(item.date))} · ${item.folder}",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary, maxLines = 1)
            Text(item.reason, style = MaterialTheme.typography.bodySmall, color = TextSecondary, maxLines = 1)
        }
    }
}

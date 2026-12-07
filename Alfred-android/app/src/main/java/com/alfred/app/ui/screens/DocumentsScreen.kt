package com.alfred.app.ui.screens

import android.app.Activity
import android.view.WindowManager
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.Badge
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Visibility
import androidx.compose.material.icons.outlined.VisibilityOff
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DatePicker
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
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
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.net.PersonalDocument
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Online
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Locale

private val DATE_IT = DateTimeFormatter.ofPattern("d MMM yyyy", Locale.ITALIAN)

private fun kindEmoji(kind: String) = when (kind) {
    "passaporto" -> "🛂"; "carta d'identità" -> "🪪"; "patente" -> "🚗"; "tessera sanitaria" -> "🏥"
    "permesso di soggiorno" -> "📄"; "assicurazione auto", "revisione auto", "bollo auto" -> "🚙"
    else -> "📁"
}

/**
 * Documenti personali con le scadenze. Restano tra l'app e il server di casa: Alfred (i modelli) non li vede,
 * e la schermata non si può catturare né mostrare nell'anteprima delle app recenti (FLAG_SECURE).
 */
@Composable
fun DocumentsScreen(vm: MainViewModel, padding: PaddingValues) {
    val data by vm.documents.collectAsStateWithLifecycle()
    var editing by remember { mutableStateOf<PersonalDocument?>(null) }
    val context = LocalContext.current

    LaunchedEffect(Unit) { vm.requestDocuments() }
    DisposableEffect(Unit) {
        val window = (context as? Activity)?.window
        window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        onDispose { window?.clearFlags(WindowManager.LayoutParams.FLAG_SECURE) }
    }

    Box(Modifier.fillMaxSize().padding(padding)) {
        val d = data
        when {
            d == null -> CircularProgressIndicator(Modifier.align(Alignment.Center), color = Orange)
            else -> LazyColumn(
                Modifier.fillMaxSize(),
                contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 12.dp, bottom = 96.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                item(key = "privacy") { PrivacyNote(d.secretsEnabled) }
                if (d.documents.isEmpty()) item(key = "empty") {
                    Column(Modifier.fillMaxWidth().padding(top = 48.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                        Icon(Icons.Outlined.Badge, null, tint = Orange, modifier = Modifier.padding(bottom = 8.dp))
                        Text("Nessun documento", style = MaterialTheme.typography.titleMedium)
                        Text("Aggiungi passaporto, carta d'identità, patente…: ti avviso io prima che scadano.",
                            color = TextSecondary, style = MaterialTheme.typography.bodyMedium,
                            modifier = Modifier.padding(top = 4.dp, start = 24.dp, end = 24.dp))
                    }
                }
                val (urgent, ok) = d.documents.partition { it.status == "expired" || it.status == "soon" }
                if (urgent.isNotEmpty()) item(key = "h1") { Header("Da rinnovare") }
                items(urgent, key = { "u${it.id}" }) { DocumentCard(it) { editing = it } }
                if (ok.isNotEmpty()) item(key = "h2") { Header(if (urgent.isEmpty()) "I tuoi documenti" else "In regola") }
                items(ok, key = { "o${it.id}" }) { DocumentCard(it) { editing = it } }
            }
        }
        ExtendedFloatingActionButton(
            onClick = { editing = PersonalDocument() },
            containerColor = Orange, contentColor = Color.White,
            icon = { Icon(Icons.Outlined.Add, null) }, text = { Text("Aggiungi documento") },
            modifier = Modifier.align(Alignment.BottomEnd).padding(16.dp),
        )
    }

    editing?.let { doc ->
        DocumentDialog(
            doc = doc,
            kinds = data?.kinds.orEmpty().ifEmpty { listOf("passaporto", "carta d'identità", "patente", "altro") },
            secretsEnabled = data?.secretsEnabled ?: true,
            onDismiss = { editing = null },
            onSave = { vm.saveDocument(it); editing = null },
            onDelete = { id -> vm.deleteDocument(id); editing = null },
        )
    }
}

@Composable
private fun PrivacyNote(secretsEnabled: Boolean) {
    Surface(shape = RoundedCornerShape(14.dp), color = OrangeSoft) {
        Row(Modifier.fillMaxWidth().padding(12.dp), verticalAlignment = Alignment.Top) {
            Icon(Icons.Outlined.Lock, null, tint = Orange)
            Spacer(Modifier.width(10.dp))
            Text(
                "Restano tra l'app e il tuo server: Alfred e i modelli AI non li vedono. " +
                    if (secretsEnabled) "Numero e note sono cifrati." else
                        "Sul server manca ALFRED_SECRET_KEY: si salvano solo tipo, intestatario e scadenza.",
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}

@Composable
private fun Header(text: String) {
    Text(text, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold,
        color = TextSecondary, modifier = Modifier.padding(top = 6.dp))
}

@Composable
private fun DocumentCard(d: PersonalDocument, onClick: () -> Unit) {
    val (label, color) = when (d.status) {
        "expired" -> "Scaduto" to Danger
        "soon" -> when (d.daysLeft) { 0 -> "Scade oggi"; 1 -> "Scade domani"; else -> "Tra ${d.daysLeft} giorni" } to Orange
        "ok" -> (d.daysLeft?.let { if (it > 365) "Oltre un anno" else "Tra $it giorni" } ?: "") to Online
        else -> "Senza scadenza" to TextSecondary
    }
    Card(
        Modifier.fillMaxWidth().clickable(onClick = onClick),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        elevation = CardDefaults.cardElevation(defaultElevation = 1.dp),
        shape = RoundedCornerShape(16.dp),
    ) {
        Row(Modifier.fillMaxWidth().padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(kindEmoji(d.kind), style = MaterialTheme.typography.headlineSmall)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(d.kind.replaceFirstChar { it.titlecase(Locale.ITALIAN) }, fontWeight = FontWeight.SemiBold)
                val who = buildString {
                    append(d.holder)
                    d.expires?.let { append(" · scade il ").append(LocalDate.parse(it).format(DATE_IT)) }
                    if (!d.mine) append(" · da ").append(d.owner)
                    else if (d.shared) append(" · condiviso")
                }
                Text(who, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            }
            if (label.isNotEmpty()) Surface(shape = RoundedCornerShape(50), color = color.copy(alpha = 0.15f)) {
                Text(label, color = color, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp))
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DocumentDialog(
    doc: PersonalDocument,
    kinds: List<String>,
    secretsEnabled: Boolean,
    onDismiss: () -> Unit,
    onSave: (PersonalDocument) -> Unit,
    onDelete: (Long) -> Unit,
) {
    val editable = doc.mine
    var kind by remember { mutableStateOf(doc.kind) }
    var holder by remember { mutableStateOf(doc.holder) }
    var number by remember { mutableStateOf(doc.number.orEmpty()) }
    var notes by remember { mutableStateOf(doc.notes.orEmpty()) }
    var expires by remember { mutableStateOf(doc.expires?.let { LocalDate.parse(it) }) }
    var shared by remember { mutableStateOf(doc.shared) }
    var kindMenu by remember { mutableStateOf(false) }
    var pickDate by remember { mutableStateOf(false) }
    var showNumber by remember { mutableStateOf(false) }
    var confirmDelete by remember { mutableStateOf(false) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(if (doc.id == null) "Nuovo documento" else if (editable) "Modifica documento" else doc.kind) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Box {
                    OutlinedButton(onClick = { kindMenu = true }, enabled = editable, modifier = Modifier.fillMaxWidth()) {
                        Text("${kindEmoji(kind)}  ${kind.replaceFirstChar { it.titlecase(Locale.ITALIAN) }}")
                    }
                    DropdownMenu(expanded = kindMenu, onDismissRequest = { kindMenu = false }) {
                        kinds.forEach { k ->
                            DropdownMenuItem(text = { Text("${kindEmoji(k)}  $k") }, onClick = { kind = k; kindMenu = false })
                        }
                    }
                }
                OutlinedTextField(
                    holder, { holder = it }, label = { Text("Intestatario") }, singleLine = true, enabled = editable,
                    keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Words),
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedButton(onClick = { pickDate = true }, enabled = editable, modifier = Modifier.fillMaxWidth()) {
                    Text(expires?.let { "Scade il ${it.format(DATE_IT)}" } ?: "Data di scadenza")
                }
                if (secretsEnabled) OutlinedTextField(
                    number, { number = it }, label = { Text("Numero (facoltativo)") }, singleLine = true, enabled = editable,
                    visualTransformation = if (showNumber) VisualTransformation.None else PasswordVisualTransformation(),
                    trailingIcon = {
                        IconButton(onClick = { showNumber = !showNumber }) {
                            Icon(if (showNumber) Icons.Outlined.VisibilityOff else Icons.Outlined.Visibility, "Mostra")
                        }
                    },
                    keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Characters),
                    modifier = Modifier.fillMaxWidth(),
                )
                if (secretsEnabled) OutlinedTextField(
                    notes, { notes = it }, label = { Text("Note (facoltative)") }, enabled = editable,
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Condividi con la famiglia")
                        Text("Lo vedono tutti e ricevono gli avvisi (utile per i figli)",
                            style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                    }
                    Switch(shared, { shared = it }, enabled = editable,
                        colors = SwitchDefaults.colors(checkedTrackColor = Orange))
                }
                if (doc.advice.isNotBlank() && doc.status != "ok") Text(
                    doc.advice, style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                )
                if (!editable) Text("Registrato da ${doc.owner}: solo lui o lei può modificarlo.",
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                if (editable && doc.id != null) TextButton(onClick = { confirmDelete = true }) {
                    Icon(Icons.Outlined.DeleteOutline, null, tint = Danger)
                    Spacer(Modifier.width(4.dp))
                    Text("Elimina documento", color = Danger)
                }
            }
        },
        confirmButton = {
            if (editable) TextButton(
                enabled = holder.isNotBlank(),
                onClick = {
                    onSave(doc.copy(kind = kind, holder = holder.trim(), number = number.trim().ifBlank { null },
                        notes = notes.trim().ifBlank { null }, expires = expires?.toString(), shared = shared))
                },
            ) { Text("Salva", color = Orange) }
            else TextButton(onClick = onDismiss) { Text("Chiudi") }
        },
        dismissButton = { if (editable) TextButton(onClick = onDismiss) { Text("Annulla") } },
    )

    if (pickDate) {
        val state = rememberDatePickerState(
            initialSelectedDateMillis = (expires ?: LocalDate.now().plusYears(1)).atStartOfDay().toInstant(ZoneOffset.UTC).toEpochMilli(),
        )
        DatePickerDialog(
            onDismissRequest = { pickDate = false },
            confirmButton = {
                TextButton(onClick = {
                    state.selectedDateMillis?.let { expires = Instant.ofEpochMilli(it).atZone(ZoneOffset.UTC).toLocalDate() }
                    pickDate = false
                }) { Text("OK") }
            },
            dismissButton = { TextButton(onClick = { pickDate = false }) { Text("Annulla") } },
        ) { DatePicker(state = state) }
    }

    if (confirmDelete) AlertDialog(
        onDismissRequest = { confirmDelete = false },
        title = { Text("Eliminare il documento?") },
        text = { Text("Spariscono anche i promemoria della scadenza.") },
        confirmButton = { TextButton(onClick = { confirmDelete = false; doc.id?.let(onDelete) }) { Text("Elimina", color = Danger) } },
        dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Annulla") } },
    )
}

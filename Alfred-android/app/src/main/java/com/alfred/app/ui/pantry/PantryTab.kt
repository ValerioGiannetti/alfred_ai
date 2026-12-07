package com.alfred.app.ui.pantry

import androidx.compose.foundation.background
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
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CalendarMonth
import androidx.compose.material.icons.outlined.DocumentScanner
import androidx.compose.material.icons.outlined.Kitchen
import androidx.compose.material.icons.outlined.QrCodeScanner
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DatePicker
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberDatePickerState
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
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.data.ProductState
import com.alfred.app.net.PantryItem
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale

private val FMT = DateTimeFormatter.ofPattern("d MMM yyyy", Locale.ITALIAN)

/** Dispensa della famiglia: scadenze (lette, scelte o stimate), scanner del codice a barre e della data. */
@Composable
fun PantryTab(vm: MainViewModel, onAskAlfred: (String) -> Unit) {
    val items by vm.pantry.collectAsStateWithLifecycle()
    val product by vm.product.collectAsStateWithLifecycle()
    var scanning by remember { mutableStateOf(false) }
    var editing by remember { mutableStateOf<PantryItem?>(null) }

    LaunchedEffect(Unit) { vm.requestPantry() }

    Box(Modifier.fillMaxSize()) {
        val list = items
        when {
            list == null -> CircularProgressIndicator(Modifier.align(Alignment.Center), color = Orange)
            list.isEmpty() -> EmptyPantry()
            else -> LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 96.dp)) {
                val today = LocalDate.now()
                val soon = list.filter { it.expires != null && LocalDate.parse(it.expires) <= today.plusDays(2) }
                if (soon.isNotEmpty()) item(key = "soon") {
                    Row(
                        Modifier.fillMaxWidth().padding(16.dp).background(OrangeSoft, RoundedCornerShape(14.dp))
                            .clickable { onAskAlfred("Cosa posso cucinare usando prima quello che sta per scadere?") }
                            .padding(14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("⏰", style = MaterialTheme.typography.titleLarge)
                        Spacer(Modifier.width(10.dp))
                        Column(Modifier.weight(1f)) {
                            Text("${soon.size} da usare presto", fontWeight = FontWeight.SemiBold)
                            Text("Tocca: il Cuoco ti dice come usarli", style = MaterialTheme.typography.bodySmall,
                                color = TextSecondary)
                        }
                    }
                }
                list.groupBy { it.category }.forEach { (cat, rows) ->
                    item(key = "h-$cat") {
                        Text(cat, style = MaterialTheme.typography.titleSmall, color = Orange, fontWeight = FontWeight.SemiBold,
                            modifier = Modifier.padding(start = 16.dp, top = 12.dp, bottom = 4.dp))
                        HorizontalDivider(Modifier.padding(horizontal = 16.dp))
                    }
                    items(rows, key = { it.id }) { p -> PantryRow(p) { editing = p } }
                }
            }
        }
        ExtendedFloatingActionButton(
            onClick = { scanning = true },
            containerColor = Orange, contentColor = Color.White,
            icon = { Icon(Icons.Outlined.QrCodeScanner, null) },
            text = { Text("Scansiona") },
            modifier = Modifier.align(Alignment.BottomEnd).padding(16.dp),
        )
    }

    if (scanning) PantryScanner(
        mode = ScanMode.BARCODE,
        onBarcode = { code, exp -> scanning = false; vm.lookupProduct(code, exp?.toString()) },
        onManual = { scanning = false; vm.manualProduct() },
        onClose = { scanning = false },
    )
    product?.let { st ->
        AddProductSheet(
            state = st,
            onSave = { name, qty, unit, expires, barcode, again ->
                vm.pantryAdd(name, qty, unit, expires, barcode)
                vm.dismissProduct()
                if (again) scanning = true
            },
            onDismiss = vm::dismissProduct,
        )
    }
    editing?.let { p ->
        EditPantrySheet(
            item = p,
            onExpiry = { d -> vm.pantrySetExpiry(p, d.toString()); editing = null },
            onConsume = { vm.pantryConsume(p); editing = null },
            onDismiss = { editing = null },
        )
    }
}

@Composable
private fun ExpiryBadge(expires: String?, estimated: Boolean) {
    if (expires == null) return
    val d = LocalDate.parse(expires)
    val left = ChronoUnit.DAYS.between(LocalDate.now(), d)
    val (text, color) = when {
        left < 0 -> "scaduto" to Danger
        left == 0L -> "oggi" to Danger
        left == 1L -> "domani" to Orange
        left <= 3 -> "tra $left gg" to Orange
        left <= 60 -> d.format(DateTimeFormatter.ofPattern("d MMM", Locale.ITALIAN)) to TextSecondary
        else -> d.format(DateTimeFormatter.ofPattern("MMM yyyy", Locale.ITALIAN)) to TextSecondary
    }
    Text((if (estimated) "≈ " else "") + text, color = color, style = MaterialTheme.typography.labelLarge,
        fontWeight = if (left <= 1) FontWeight.Bold else FontWeight.Normal)
}

@Composable
private fun PantryRow(p: PantryItem, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(p.name, style = MaterialTheme.typography.bodyLarge)
            if (p.label.isNotBlank()) Text(p.label, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        }
        ExpiryBadge(p.expires, p.estimated)
    }
}

@Composable
private fun EmptyPantry() {
    Column(Modifier.fillMaxSize().padding(32.dp), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center) {
        Box(Modifier.size(72.dp).background(OrangeSoft, RoundedCornerShape(36.dp)), contentAlignment = Alignment.Center) {
            Icon(Icons.Outlined.Kitchen, null, tint = Orange, modifier = Modifier.size(36.dp))
        }
        Spacer(Modifier.height(16.dp))
        Text("La dispensa è vuota", style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(4.dp))
        Text("Scansiona i prodotti, oppure dalla lista spunta quello che hai preso e tocca \"Ho fatto la spesa\".",
            style = MaterialTheme.typography.bodyMedium, color = TextSecondary)
    }
}

// ------------------------------------------------------------------------------------------ aggiunta
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun AddProductSheet(
    state: ProductState,
    onSave: (name: String, qty: Double?, unit: String?, expires: String?, barcode: String?, again: Boolean) -> Unit,
    onDismiss: () -> Unit,
) {
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = Color.White) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp).padding(bottom = 24.dp).navigationBarsPadding()) {
            when (state) {
                is ProductState.Loading -> Row(Modifier.padding(vertical = 24.dp), verticalAlignment = Alignment.CenterVertically) {
                    CircularProgressIndicator(color = Orange, modifier = Modifier.size(24.dp), strokeWidth = 2.dp)
                    Spacer(Modifier.width(12.dp))
                    Text("Cerco il prodotto ${state.barcode}…", color = TextSecondary)
                }
                is ProductState.Ready -> ProductForm(state, onSave)
            }
        }
    }
}

@Composable
private fun ProductForm(
    state: ProductState.Ready,
    onSave: (String, Double?, String?, String?, String?, Boolean) -> Unit,
) {
    val p = state.product
    var name by remember { mutableStateOf(p.name.orEmpty()) }
    var qtyText by remember { mutableStateOf(p.qty?.let { if (it % 1.0 == 0.0) it.toLong().toString() else it.toString() } ?: "") }
    val unit = p.unit
    // scadenza: letta dal codice 2D > scelta/letta ora > stimata dal server
    var expiry by remember { mutableStateOf(state.expiry?.let { LocalDate.parse(it) }) }
    var expirySource by remember { mutableStateOf(if (state.expiry != null) "dal codice" else null) }
    var readDate by remember { mutableStateOf(false) }
    var pickDate by remember { mutableStateOf(false) }

    val title = when {
        p.found -> "Prodotto trovato" + (if (p.source == "famiglia") " (nome già usato in famiglia)" else "")
        p.barcode.isNotEmpty() -> "Prodotto non trovato: dagli un nome, lo ricorderò"
        else -> "Aggiungi in dispensa"
    }
    Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
    p.brand?.let { Text(it, color = TextSecondary, style = MaterialTheme.typography.bodySmall) }
    if (p.source == "off") Text("Dati: Open Food Facts (licenza ODbL)", color = TextSecondary,
        style = MaterialTheme.typography.labelSmall)
    Spacer(Modifier.height(12.dp))
    OutlinedTextField(name, { name = it }, Modifier.fillMaxWidth(), label = { Text("Nome") }, singleLine = true,
        keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences))
    Spacer(Modifier.height(8.dp))
    OutlinedTextField(qtyText, { qtyText = it.filter { c -> c.isDigit() || c == ',' || c == '.' } }, Modifier.fillMaxWidth(),
        label = { Text("Quantità" + (unit?.let { " ($it)" } ?: "")) }, singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))

    Spacer(Modifier.height(12.dp))
    Text("Scadenza", style = MaterialTheme.typography.titleSmall)
    Text(
        when {
            expiry != null -> "${expiry!!.format(FMT)} · $expirySource"
            p.expiresEstimate != null -> "≈ ${LocalDate.parse(p.expiresEstimate).format(FMT)} · stimata dal tipo di alimento"
            else -> "Nessuna (prodotto non deperibile?)"
        },
        color = if (expiry != null) Color.Unspecified else TextSecondary,
    )
    Row(Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(onClick = { readDate = true }) {
            Icon(Icons.Outlined.DocumentScanner, null, Modifier.size(18.dp)); Spacer(Modifier.width(6.dp)); Text("Leggi la data")
        }
        OutlinedButton(onClick = { pickDate = true }) {
            Icon(Icons.Outlined.CalendarMonth, null, Modifier.size(18.dp)); Spacer(Modifier.width(6.dp)); Text("Scegli")
        }
    }
    Spacer(Modifier.height(16.dp))
    val qty = qtyText.replace(',', '.').toDoubleOrNull()
    val barcode = p.barcode.ifBlank { null }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(enabled = name.isNotBlank(), onClick = { onSave(name, qty, unit, expiry?.toString(), barcode, true) }) {
            Text("Salva e scansiona un altro")
        }
        Button(enabled = name.isNotBlank(), colors = ButtonDefaults.buttonColors(containerColor = Orange),
            onClick = { onSave(name, qty, unit, expiry?.toString(), barcode, false) }) { Text("Salva") }
    }

    if (readDate) PantryScanner(
        mode = ScanMode.EXPIRY,
        onExpiry = { d, monthOnly -> readDate = false; expiry = d; expirySource = if (monthOnly) "letta (fine mese)" else "letta dalla confezione" },
        onManual = { readDate = false; pickDate = true },
        onClose = { readDate = false },
    )
    if (pickDate) DateDialog(expiry ?: p.expiresEstimate?.let { LocalDate.parse(it) } ?: LocalDate.now().plusDays(7),
        onPick = { expiry = it; expirySource = "scelta da te"; pickDate = false }, onDismiss = { pickDate = false })
}

// ------------------------------------------------------------------------------------------ modifica
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun EditPantrySheet(item: PantryItem, onExpiry: (LocalDate) -> Unit, onConsume: () -> Unit, onDismiss: () -> Unit) {
    var readDate by remember { mutableStateOf(false) }
    var pickDate by remember { mutableStateOf(false) }
    ModalBottomSheet(onDismissRequest = onDismiss, containerColor = Color.White) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp).padding(bottom = 24.dp).navigationBarsPadding(),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(item.name, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            Text(
                item.expires?.let { (if (item.estimated) "Scadenza stimata: ≈ " else "Scade il ") + LocalDate.parse(it).format(FMT) }
                    ?: "Senza scadenza",
                color = TextSecondary,
            )
            if (item.estimated) Text("Controlla la data sulla confezione e correggila: gli avvisi saranno più precisi.",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { readDate = true }) { Text("Leggi la data") }
                OutlinedButton(onClick = { pickDate = true }) { Text("Scegli la data") }
            }
            Button(onClick = onConsume, colors = ButtonDefaults.buttonColors(containerColor = Orange),
                modifier = Modifier.fillMaxWidth()) { Text("Usato / finito") }
        }
    }
    if (readDate) PantryScanner(
        mode = ScanMode.EXPIRY,
        onExpiry = { d, _ -> readDate = false; onExpiry(d) },
        onManual = { readDate = false; pickDate = true },
        onClose = { readDate = false },
    )
    if (pickDate) DateDialog(item.expires?.let { LocalDate.parse(it) } ?: LocalDate.now(),
        onPick = { pickDate = false; onExpiry(it) }, onDismiss = { pickDate = false })
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DateDialog(initial: LocalDate, onPick: (LocalDate) -> Unit, onDismiss: () -> Unit) {
    val state = rememberDatePickerState(initialSelectedDateMillis = initial.atStartOfDay().toInstant(ZoneOffset.UTC).toEpochMilli())
    DatePickerDialog(
        onDismissRequest = onDismiss,
        confirmButton = {
            TextButton(onClick = {
                state.selectedDateMillis?.let { onPick(Instant.ofEpochMilli(it).atZone(ZoneOffset.UTC).toLocalDate()) }
            }) { Text("OK") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Annulla") } },
    ) { DatePicker(state = state) }
}

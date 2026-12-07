package com.alfred.app.ui.screens

import androidx.activity.compose.BackHandler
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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.DirectionsCar
import androidx.compose.material.icons.outlined.Hotel
import androidx.compose.material.icons.outlined.Luggage
import androidx.compose.material.icons.outlined.Place
import androidx.compose.material.icons.outlined.Restaurant
import androidx.compose.material.icons.outlined.Star
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.net.Trip
import com.alfred.app.net.TripCheck
import com.alfred.app.net.TripItem
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeSoft
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale

private val IT = Locale.ITALIAN
private val DAY_FMT = DateTimeFormatter.ofPattern("EEE d MMM", IT)
private val SHORT_FMT = DateTimeFormatter.ofPattern("d MMM", IT)

/**
 * Viaggi della famiglia: si creano parlando con Alfred ("organizziamo un weekend a Firenze"), qui si consultano
 * l'itinerario e si spunta la lista bagagli. Tutto è condiviso con chi parte.
 */
@Composable
fun TripsScreen(vm: MainViewModel, padding: PaddingValues, onAskAlfred: (String) -> Unit) {
    val trips by vm.trips.collectAsStateWithLifecycle()
    var openId by rememberSaveable { mutableStateOf<Long?>(null) }

    LaunchedEffect(Unit) { vm.requestTrips() }

    val open = trips?.firstOrNull { it.id == openId }
    Box(Modifier.fillMaxSize().padding(padding)) {
        when {
            trips == null -> CircularProgressIndicator(Modifier.align(Alignment.Center), color = Orange)
            open != null -> {
                BackHandler { openId = null }
                TripDetail(open, vm, onBack = { openId = null }, onAskAlfred = onAskAlfred)
            }
            trips!!.isEmpty() -> EmptyTrips(onAskAlfred)
            else -> LazyColumn(
                Modifier.fillMaxSize(),
                contentPadding = PaddingValues(16.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                items(trips!!, key = { it.id }) { t -> TripCard(t) { openId = t.id } }
                item {
                    AssistChip(
                        onClick = { onAskAlfred("Voglio organizzare un nuovo viaggio") },
                        label = { Text("Nuovo viaggio con Alfred") },
                        leadingIcon = { Icon(Icons.Outlined.Add, null, Modifier.size(18.dp)) },
                    )
                }
            }
        }
    }
}

private fun countdown(t: Trip): String {
    val today = LocalDate.now()
    val start = LocalDate.parse(t.startDate)
    val left = ChronoUnit.DAYS.between(today, start)
    return when {
        left > 1 -> "tra $left giorni"
        left == 1L -> "domani"
        else -> "in corso"
    }
}

private fun dates(t: Trip): String =
    "${LocalDate.parse(t.startDate).format(SHORT_FMT)} → ${LocalDate.parse(t.endDate).format(SHORT_FMT)} · " +
        if (t.nights == 1) "1 notte" else "${t.nights} notti"

@Composable
private fun TripCard(t: Trip, onClick: () -> Unit) {
    val done = t.checklist.count { it.checked }
    Card(
        Modifier.fillMaxWidth().clickable(onClick = onClick),
        shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = OrangeSoft),
    ) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(t.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.weight(1f))
                Text(countdown(t), style = MaterialTheme.typography.labelLarge, color = Orange)
            }
            Spacer(Modifier.height(2.dp))
            Text("📍 ${t.destination} · ${dates(t)}", style = MaterialTheme.typography.bodyMedium)
            if (t.travelers.isNotEmpty()) Text(
                "Con ${t.travelers.joinToString(", ")}",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            t.docWarnings.forEach {
                Text("⚠️ $it", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error,
                    modifier = Modifier.padding(top = 6.dp))
            }
            if (t.checklist.isNotEmpty()) {
                Spacer(Modifier.height(10.dp))
                LinearProgressIndicator(
                    progress = { done.toFloat() / t.checklist.size },
                    modifier = Modifier.fillMaxWidth(),
                    color = Orange,
                    trackColor = Color.White,
                )
                Text("Valigia e preparativi: $done/${t.checklist.size}",
                    style = MaterialTheme.typography.labelSmall, modifier = Modifier.padding(top = 4.dp))
            }
        }
    }
}

@Composable
private fun TripDetail(t: Trip, vm: MainViewModel, onBack: () -> Unit, onAskAlfred: (String) -> Unit) {
    var tab by rememberSaveable { mutableIntStateOf(0) }
    var confirmCancel by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(end = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Outlined.ArrowBack, "Indietro") }
            Column(Modifier.weight(1f)) {
                Text(t.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                Text("${t.destination} · ${dates(t)} · ${countdown(t)}", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            TextButton(onClick = { confirmCancel = true }) { Text("Annulla viaggio") }
        }
        t.docWarnings.forEach {
            Text("⚠️ $it · aggiorna la sezione Documenti", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(horizontal = 16.dp, vertical = 2.dp))
        }
        val info = listOfNotNull(t.transport?.let { "🚆 $it" }, t.lodging?.let { "🏨 $it" }, t.notes)
        if (info.isNotEmpty()) Text(info.joinToString("\n"), style = MaterialTheme.typography.bodySmall,
            modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp))
        TabRow(selectedTabIndex = tab, containerColor = Color.Transparent, contentColor = Orange) {
            Tab(tab == 0, { tab = 0 }, text = { Text("Itinerario") })
            Tab(tab == 1, { tab = 1 }, text = {
                Text("Valigia ${t.checklist.count { it.checked }}/${t.checklist.size}")
            })
        }
        if (tab == 0) Itinerary(t, onRemove = { vm.tripRemoveItem(t, it) }, onAskAlfred = onAskAlfred)
        else Checklist(t, vm, onAskAlfred)
    }
    if (confirmCancel) AlertDialog(
        onDismissRequest = { confirmCancel = false },
        title = { Text("Annullare \"${t.title}\"?") },
        text = { Text("Sparisce dall'elenco per tutta la famiglia. Le prenotazioni già fatte non vengono disdette.") },
        confirmButton = { TextButton(onClick = { confirmCancel = false; vm.tripCancel(t); onBack() }) { Text("Annulla viaggio") } },
        dismissButton = { TextButton(onClick = { confirmCancel = false }) { Text("Tieni") } },
    )
}

private fun kindIcon(kind: String): ImageVector = when (kind) {
    "trasporto" -> Icons.Outlined.DirectionsCar
    "alloggio" -> Icons.Outlined.Hotel
    "cibo" -> Icons.Outlined.Restaurant
    "attività" -> Icons.Outlined.Star
    else -> Icons.Outlined.Place
}

@Composable
private fun Itinerary(t: Trip, onRemove: (TripItem) -> Unit, onAskAlfred: (String) -> Unit) {
    // tutti i giorni del viaggio, anche quelli ancora vuoti
    val start = LocalDate.parse(t.startDate)
    val days = (0..t.nights).map { start.plusDays(it.toLong()) }
    val byDay = t.items.groupBy { it.day }
    val uriHandler = androidx.compose.ui.platform.LocalUriHandler.current
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp)) {
        days.forEachIndexed { i, d ->
            item(key = "d-$d") {
                Text(
                    "Giorno ${i + 1} · ${d.format(DAY_FMT)}",
                    style = MaterialTheme.typography.titleSmall, color = Orange, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.padding(start = 16.dp, top = 16.dp, bottom = 4.dp),
                )
                HorizontalDivider(Modifier.padding(horizontal = 16.dp))
            }
            val list = byDay[d.toString()].orEmpty()
            if (list.isEmpty()) item(key = "e-$d") {
                Text("Libero", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp))
            }
            items(list, key = { it.id }) { item ->
                Row(Modifier.fillMaxWidth().padding(start = 16.dp, top = 8.dp), verticalAlignment = Alignment.Top) {
                    Text(item.time ?: "—", style = MaterialTheme.typography.labelLarge, modifier = Modifier.width(48.dp))
                    Icon(kindIcon(item.kind), null, tint = Orange, modifier = Modifier.size(20.dp))
                    Spacer(Modifier.width(8.dp))
                    Column(Modifier.weight(1f)) {
                        Text(item.title, style = MaterialTheme.typography.bodyLarge)
                        val sub = listOfNotNull(item.place, item.notes, item.bookingRef?.let { "Prenotazione: $it" })
                        if (sub.isNotEmpty()) Text(sub.joinToString(" · "), style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                        item.link?.takeIf { it.startsWith("https://") }?.let { url ->
                            Text(
                                if (item.kind == "trasporto" && item.bookingRef == null) "Apri per prenotare ↗" else "Apri ↗",
                                style = MaterialTheme.typography.labelLarge, color = Orange,
                                modifier = Modifier.padding(top = 2.dp).clickable { uriHandler.openUri(url) },
                            )
                        }
                    }
                    IconButton(onClick = { onRemove(item) }) {
                        Icon(Icons.Outlined.Close, "Togli ${item.title}", tint = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        }
        item {
            AssistChip(
                onClick = { onAskAlfred("Organizzami l'itinerario del viaggio \"${t.title}\" a ${t.destination}") },
                label = { Text(if (t.items.isEmpty()) "Chiedi l'itinerario ad Alfred" else "Modifica con Alfred") },
                leadingIcon = { Icon(Icons.AutoMirrored.Outlined.Chat, null, Modifier.size(18.dp)) },
                modifier = Modifier.padding(16.dp),
            )
        }
    }
}

@Composable
private fun Checklist(t: Trip, vm: MainViewModel, onAskAlfred: (String) -> Unit) {
    var text by rememberSaveable { mutableStateOf("") }
    val add = {
        text.split(",", ";").map { it.trim() }.filter { it.isNotEmpty() }.forEach { vm.tripAddCheck(t, it) }
        text = ""
    }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp)) {
        item {
            Row(Modifier.fillMaxWidth().padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = text, onValueChange = { text = it }, modifier = Modifier.weight(1f),
                    placeholder = { Text("Aggiungi in valigia…") }, singleLine = true, shape = RoundedCornerShape(14.dp),
                    keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Done),
                    keyboardActions = KeyboardActions(onDone = { add() }),
                )
                IconButton(onClick = add, enabled = text.isNotBlank()) { Icon(Icons.Outlined.Add, "Aggiungi", tint = Orange) }
            }
        }
        if (t.checklist.isEmpty()) item {
            AssistChip(
                onClick = { onAskAlfred("Preparami la lista bagagli per \"${t.title}\"") },
                label = { Text("Chiedi la lista ad Alfred") },
                leadingIcon = { Icon(Icons.Outlined.Luggage, null, Modifier.size(18.dp)) },
                modifier = Modifier.padding(horizontal = 16.dp),
            )
        }
        t.checklist.groupBy { it.category }.forEach { (cat, rows) ->
            item(key = "c-$cat") {
                Text("$cat  ${rows.count { it.checked }}/${rows.size}", style = MaterialTheme.typography.titleSmall,
                    color = Orange, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.padding(start = 16.dp, top = 12.dp, bottom = 4.dp))
                HorizontalDivider(Modifier.padding(horizontal = 16.dp))
            }
            items(rows, key = { it.id }) { c -> CheckRow(c, { vm.tripToggle(t, c) }, { vm.tripRemoveCheck(t, c) }) }
        }
    }
}

@Composable
private fun CheckRow(c: TripCheck, onToggle: () -> Unit, onRemove: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onToggle).padding(horizontal = 4.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Checkbox(c.checked, { onToggle() }, colors = CheckboxDefaults.colors(checkedColor = Orange))
        Text(c.text, Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge,
            textDecoration = if (c.checked) TextDecoration.LineThrough else null,
            color = if (c.checked) MaterialTheme.colorScheme.onSurfaceVariant else Color.Unspecified)
        IconButton(onClick = onRemove) {
            Icon(Icons.Outlined.Close, "Togli ${c.text}", tint = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun EmptyTrips(onAskAlfred: (String) -> Unit) {
    Column(Modifier.fillMaxSize().padding(32.dp), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center) {
        Box(Modifier.size(72.dp).background(OrangeSoft, RoundedCornerShape(36.dp)), contentAlignment = Alignment.Center) {
            Icon(Icons.Outlined.Luggage, null, tint = Orange, modifier = Modifier.size(36.dp))
        }
        Spacer(Modifier.height(16.dp))
        Text("Nessun viaggio in programma", style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(4.dp))
        Text("Di' ad Alfred dove vuoi andare e quando: prepara itinerario, valigia e controlla i documenti.",
            style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.height(16.dp))
        AssistChip(
            onClick = { onAskAlfred("Voglio organizzare un viaggio") },
            label = { Text("Organizza un viaggio") },
            leadingIcon = { Icon(Icons.AutoMirrored.Outlined.Chat, null, Modifier.size(18.dp)) },
        )
    }
}

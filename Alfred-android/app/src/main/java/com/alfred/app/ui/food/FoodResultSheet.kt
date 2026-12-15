package com.alfred.app.ui.food

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CheckBox
import androidx.compose.material.icons.outlined.CheckBoxOutlineBlank
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.alfred.app.data.FoodAnalysis
import com.alfred.app.net.FoodItem
import com.alfred.app.net.PlanItem
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Divider
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import java.time.LocalTime
import kotlinx.coroutines.launch

/**
 * Dopo lo scanner: foto + cibi riconosciuti sul telefono, poi le calorie calcolate dall'agent.
 * L'utente sceglie a quale pasto del piano di oggi corrisponde (o "Extra") e salva.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun FoodResultSheet(
    capture: ScanCapture?,
    analysis: FoodAnalysis,
    todayMeals: List<Pair<Int, PlanItem>>,
    onRetry: () -> Unit,
    onSave: (title: String, items: List<FoodItem>, kcal: Int, plannedIndex: Int?) -> Unit,
    onDismiss: () -> Unit,
    /** Pasto scritto a mano (senza foto): la descrizione dell'utente. */
    description: String? = null,
    /** «Non è giusto? Dimmi cos'è»: rianalizza (la stessa foto) seguendo l'indicazione dell'utente. */
    onCorrect: (String) -> Unit = {},
    /** Un alimento rinominato o aggiunto a mano («pane 50 g»): stima dal server, senza toccare il resto. */
    onLookup: suspend (String) -> List<FoodItem>? = { null },
    /** «riso» → «risotto ai funghi»: il server se lo ricorda per le foto successive. */
    onCorrection: (String, String) -> Unit = { _, _ -> },
) {
    val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    var linked by remember { mutableStateOf(suggestMeal(todayMeals)) }
    var excluded by remember(analysis) { mutableStateOf(setOf<Int>()) }
    var manualKcal by remember { mutableStateOf("") }
    // gli alimenti si possono correggere: si parte da quelli riconosciuti
    var items by remember(analysis) { mutableStateOf((analysis as? FoodAnalysis.Done)?.result?.items.orEmpty()) }
    var editing by remember { mutableStateOf<Int?>(null) }        // indice, oppure -1 = nuovo alimento
    var busy by remember { mutableStateOf(false) }
    var fixText by remember(analysis) { mutableStateOf("") }
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    var lookupError by remember { mutableStateOf<String?>(null) }

    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = sheet, containerColor = Color.White) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp).navigationBarsPadding().padding(bottom = 16.dp)
        ) {
            if (capture == null) Row(verticalAlignment = Alignment.CenterVertically) {
                Text("✏️", style = MaterialTheme.typography.headlineMedium)
                Spacer(Modifier.width(14.dp))
                Column(Modifier.weight(1f)) {
                    Text("Scritto a mano", style = MaterialTheme.typography.labelMedium, color = TextSecondary)
                    Text(description.orEmpty().replaceFirstChar { it.titlecase() },
                        style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                }
            } else Row(verticalAlignment = Alignment.CenterVertically) {
                Image(
                    capture.preview.asImageBitmap(), contentDescription = "Foto del pasto",
                    contentScale = ContentScale.Crop,
                    modifier = Modifier.size(84.dp).clip(RoundedCornerShape(16.dp)),
                )
                Spacer(Modifier.width(14.dp))
                Column(Modifier.weight(1f)) {
                    Text("Riconosciuto", style = MaterialTheme.typography.labelMedium, color = TextSecondary)
                    Text(
                        capture.labels.firstOrNull()?.name ?: "Piatto",
                        style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold,
                    )
                    if (capture.labels.size > 1) Text(
                        capture.labels.drop(1).take(3).joinToString(" · ") { it.name },
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary, maxLines = 1,
                    )
                }
            }
            Spacer(Modifier.height(16.dp))

            when (analysis) {
                is FoodAnalysis.Idle, is FoodAnalysis.Analyzing -> Row(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(OrangeSoft).padding(16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    CircularProgressIndicator(color = Orange, modifier = Modifier.size(24.dp), strokeWidth = 3.dp)
                    Spacer(Modifier.width(12.dp))
                    Text("Il nutrizionista sta stimando porzioni e calorie…", style = MaterialTheme.typography.bodyMedium)
                }

                is FoodAnalysis.Failed -> {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Outlined.ErrorOutline, null, tint = Danger)
                        Spacer(Modifier.width(8.dp))
                        Text(analysis.message, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
                        OutlinedButton(onClick = onRetry) { Text("Riprova", color = Orange) }
                    }
                    Spacer(Modifier.height(12.dp))
                    CorrectBox(fixText, { fixText = it }, "Dimmi cos'è (es. «carbonara, porzione piccola»)") {
                        onCorrect(fixText)
                    }
                    Spacer(Modifier.height(12.dp))
                    OutlinedTextField(
                        value = manualKcal,
                        onValueChange = { manualKcal = it.filter(Char::isDigit).take(4) },
                        label = { Text("Oppure inserisci le kcal a mano") },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        singleLine = true, modifier = Modifier.fillMaxWidth(),
                    )
                }

                is FoodAnalysis.Done -> {
                    val r = analysis.result
                    items.forEachIndexed { i, item ->
                        FoodRow(item, included = i !in excluded, onEdit = { editing = i }) {
                            excluded = if (i in excluded) excluded - i else excluded + i
                        }
                        HorizontalDivider(color = Divider)
                    }
                    androidx.compose.material3.TextButton(onClick = { editing = -1 }, enabled = !busy) {
                        Text(if (busy) "Calcolo…" else "+ Aggiungi alimento", color = Orange)
                    }
                    lookupError?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = Danger) }
                    val kept = items.filterIndexed { i, _ -> i !in excluded }
                    Spacer(Modifier.height(10.dp))
                    Row(verticalAlignment = Alignment.Bottom) {
                        Text("Totale", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                        Text(
                            "${kept.sumOf { it.kcal }} kcal",
                            style = MaterialTheme.typography.headlineSmall, color = OrangeDark, fontWeight = FontWeight.Bold,
                        )
                    }
                    MacroRow(kept)
                    r.notes?.let {
                        Spacer(Modifier.height(8.dp))
                        Text(it, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                    }
                    Spacer(Modifier.height(12.dp))
                    CorrectBox(fixText, { fixText = it }, "Non è giusto? Dimmi cos'è") {
                        // il piatto riconosciuto era sbagliato: il server se lo ricorda per le prossime foto
                        if (capture != null) items.firstOrNull()?.let { onCorrection(it.name, fixText) }
                        onCorrect(fixText)
                    }
                }
            }

            // collegamento al pasto del piano
            if (todayMeals.isNotEmpty()) {
                Spacer(Modifier.height(18.dp))
                Text("È il pasto di oggi…", style = MaterialTheme.typography.labelLarge)
                LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 6.dp)) {
                    items(todayMeals) { (idx, meal) ->
                        FilterChip(
                            selected = linked == idx, onClick = { linked = idx },
                            label = { Text(listOfNotNull(meal.time, meal.title).joinToString(" · ")) },
                            colors = FilterChipDefaults.filterChipColors(selectedContainerColor = Orange, selectedLabelColor = Color.White),
                        )
                    }
                    item {
                        FilterChip(
                            selected = linked == null, onClick = { linked = null }, label = { Text("Extra") },
                            colors = FilterChipDefaults.filterChipColors(selectedContainerColor = Orange, selectedLabelColor = Color.White),
                        )
                    }
                }
            }

            Spacer(Modifier.height(20.dp))
            val done = analysis as? FoodAnalysis.Done
            val kept = if (done != null) items.filterIndexed { i, _ -> i !in excluded } else emptyList()
            val kcal = if (done != null) kept.sumOf { it.kcal } else manualKcal.toIntOrNull() ?: 0
            Button(
                onClick = {
                    val title = linked?.let { l -> todayMeals.firstOrNull { it.first == l }?.second?.title }
                        ?: description?.trim()?.replaceFirstChar { it.titlecase() }
                        ?: kept.joinToString(", ") { it.name }.ifBlank { capture?.labels?.firstOrNull()?.name ?: "Pasto" }
                    onSave(title, kept, kcal, linked)
                },
                enabled = kcal > 0,
                colors = ButtonDefaults.buttonColors(containerColor = Orange),
                shape = RoundedCornerShape(14.dp),
                modifier = Modifier.fillMaxWidth().height(52.dp),
            ) { Text(if (kcal > 0) "Registra pasto · $kcal kcal" else "Registra pasto", fontWeight = FontWeight.SemiBold) }
        }
    }
    editing?.let { idx ->
        val current = items.getOrNull(idx)
        FoodEditDialog(current, onDismiss = { editing = null }) { name, g ->
            editing = null
            if (current != null && name.equals(current.name, ignoreCase = true)) {
                // stesso alimento, grammi diversi: ricalcolo in proporzione, senza server
                if (g != null) items = items.toMutableList().also { it[idx] = current.scaledTo(g) }
                return@FoodEditDialog
            }
            busy = true
            scope.launch {
                val found = onLookup(name + (g?.let { " $it g" } ?: ""))
                busy = false
                if (found.isNullOrEmpty()) {
                    lookupError = "Non riesco a stimare «$name»: riprova o controlla la connessione"
                    return@launch
                }
                lookupError = null
                val fixed = listOf(found.first().copy(name = name.replaceFirstChar { it.titlecase() })) + found.drop(1)
                items = if (current == null) items + fixed
                        else items.toMutableList().also { it.removeAt(idx); it.addAll(idx, fixed) }
                if (current != null) onCorrection(current.name, name)
            }
        }
    }
}

/** Campo «Dimmi cos'è» + pulsante: rianalizza seguendo l'indicazione (anche dettata con il microfono della tastiera). */
@Composable
private fun CorrectBox(value: String, onChange: (String) -> Unit, label: String, onSend: () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        OutlinedTextField(
            value = value, onValueChange = { onChange(it.take(200)) }, label = { Text(label) },
            singleLine = true, modifier = Modifier.weight(1f),
        )
        Spacer(Modifier.width(8.dp))
        OutlinedButton(onClick = onSend, enabled = value.isNotBlank()) { Text("Rianalizza", color = Orange) }
    }
}

/** Correzione di un alimento: nome e grammi. Solo i grammi → ricalcolo in proporzione; nome nuovo → stima dal server. */
@Composable
internal fun FoodEditDialog(item: FoodItem?, onDismiss: () -> Unit, onDone: (name: String, grams: Int?) -> Unit) {
    var name by remember { mutableStateOf(item?.name.orEmpty()) }
    var grams by remember { mutableStateOf(item?.grams?.toString().orEmpty()) }
    androidx.compose.material3.AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(if (item == null) "Aggiungi alimento" else "Correggi alimento") },
        text = {
            Column {
                OutlinedTextField(value = name, onValueChange = { name = it.take(60) }, label = { Text("Cos'è") },
                    singleLine = true, modifier = Modifier.fillMaxWidth())
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(value = grams, onValueChange = { grams = it.filter(Char::isDigit).take(4) },
                    label = { Text("Grammi (vuoto = porzione tipica)") }, singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    modifier = Modifier.fillMaxWidth())
            }
        },
        confirmButton = {
            androidx.compose.material3.TextButton(onClick = { onDone(name.trim(), grams.toIntOrNull()) },
                enabled = name.isNotBlank()) { Text("OK", color = Orange) }
        },
        dismissButton = { androidx.compose.material3.TextButton(onClick = onDismiss) { Text("Annulla") } },
    )
}

/** Stesso alimento, grammi diversi: kcal e macro in proporzione. */
internal fun FoodItem.scaledTo(g: Int): FoodItem {
    val old = grams ?: return copy(grams = g)
    if (old <= 0) return copy(grams = g)
    val f = g.toFloat() / old
    return copy(grams = g, kcal = (kcal * f).toInt(), protein = protein?.times(f), carbs = carbs?.times(f),
        fat = fat?.times(f))
}

@Composable
private fun FoodRow(item: FoodItem, included: Boolean, onEdit: () -> Unit, onToggle: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        androidx.compose.material3.IconButton(onClick = onToggle, modifier = Modifier.size(32.dp)) {
            Icon(
                if (included) Icons.Outlined.CheckBox else Icons.Outlined.CheckBoxOutlineBlank,
                contentDescription = if (included) "Escludi" else "Includi",
                tint = if (included) Orange else TextSecondary,
            )
        }
        Spacer(Modifier.width(8.dp))
        Column(Modifier.weight(1f).clickable(onClick = onEdit)) {
            Text(item.name + "  ✏️", style = MaterialTheme.typography.bodyLarge, color = if (included) Color.Unspecified else TextSecondary)
            Text(
                listOfNotNull(
                    item.grams?.let { "$it g" },
                    item.confidence?.let { "${(it * 100).toInt()}% sicuro" },
                ).joinToString(" · "),
                style = MaterialTheme.typography.bodySmall, color = TextSecondary,
            )
        }
        Text("${item.kcal} kcal", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
    }
}

@Composable
private fun MacroRow(items: List<FoodItem>) {
    val p = items.mapNotNull { it.protein }.sum()
    val c = items.mapNotNull { it.carbs }.sum()
    val f = items.mapNotNull { it.fat }.sum()
    if (p + c + f <= 0f) return
    Spacer(Modifier.height(10.dp))
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        listOf("Proteine" to p, "Carboidrati" to c, "Grassi" to f).forEach { (label, v) ->
            Surface(shape = RoundedCornerShape(12.dp), color = OrangeSoft, modifier = Modifier.weight(1f)) {
                Column(Modifier.padding(10.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    Text("${v.toInt()} g", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold, color = OrangeDark)
                    Text(label, style = MaterialTheme.typography.labelSmall, color = TextSecondary)
                }
            }
        }
    }
}

/** Suggerisce il pasto del piano più vicino all'ora attuale. */
private fun suggestMeal(meals: List<Pair<Int, PlanItem>>): Int? {
    val now = LocalTime.now().toSecondOfDay()
    return meals.minByOrNull { (_, m) ->
        val t = m.time?.replace('.', ':')?.let { runCatching { LocalTime.parse(it.padStart(5, '0')) }.getOrNull() }
        t?.let { kotlin.math.abs(it.toSecondOfDay() - now) } ?: Int.MAX_VALUE
    }?.first
}

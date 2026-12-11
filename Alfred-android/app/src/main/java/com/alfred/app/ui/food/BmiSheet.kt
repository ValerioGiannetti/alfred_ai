package com.alfred.app.ui.food

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.net.BodyData
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Online
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

private val Under = Color(0xFF4A90D9)
private val DAY = DateTimeFormatter.ofPattern("d MMM", Locale.ITALIAN)

/** Fasce OMS sulla barra: 15 → 40 di BMI. */
private val SCALE = listOf(15f to Under, 18.5f to Online, 25f to Orange, 30f to Danger, 40f to Danger)

private fun bandColor(band: String?) = when (band) {
    "under" -> Under; "normal" -> Online; "over" -> Orange; "obese" -> Danger; else -> TextSecondary
}

private fun fmt(v: Float) = if (v % 1f == 0f) v.toInt().toString() else String.format(Locale.ITALIAN, "%.1f", v)

/**
 * Peso, altezza e BMI. Il calcolo lo fa il server (stesse regole che vede il nutrizionista):
 * qui si inseriscono i dati e si vede l'andamento del peso. Presentato come indicazione, non come voto.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun BmiSheet(vm: MainViewModel, onDismiss: () -> Unit, onBodyScan: (() -> Unit)? = null) {
    val body by vm.body.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.requestBody() }
    var weight by remember(body?.weightKg) { mutableStateOf(body?.weightKg?.let(::fmt).orEmpty()) }
    var height by remember(body?.heightCm) { mutableStateOf(body?.heightCm?.toString().orEmpty()) }
    val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)

    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = sheet, containerColor = Color.White) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp).navigationBarsPadding().padding(bottom = 16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text("Peso, BMI e fabbisogno", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            body?.let { BmiSummary(it) }

            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedTextField(
                    weight, { weight = it.replace(',', '.').filter { c -> c.isDigit() || c == '.' }.take(5) },
                    label = { Text("Peso (kg)") }, singleLine = true, modifier = Modifier.weight(1f),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                )
                OutlinedTextField(
                    height, { height = it.filter(Char::isDigit).take(3) },
                    label = { Text("Altezza (cm)") }, singleLine = true, modifier = Modifier.weight(1f),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                )
            }
            val w = weight.toFloatOrNull()
            val h = height.toIntOrNull()
            val changed = (w != null && w != body?.weightKg) || (h != null && h != body?.heightCm)
            Button(
                onClick = {
                    vm.updateBody(com.alfred.app.net.BodyUpdate(
                        weightKg = w?.takeIf { it != body?.weightKg }, heightCm = h?.takeIf { it != body?.heightCm }))
                },
                enabled = changed && (w == null || w in 20f..400f) && (h == null || h in 100..250),
                colors = ButtonDefaults.buttonColors(containerColor = Orange),
                shape = RoundedCornerShape(14.dp), modifier = Modifier.fillMaxWidth().height(50.dp),
            ) { Text("Salva", fontWeight = FontWeight.SemiBold) }
            Text("Il nutrizionista usa questi dati per calorie e piani. Puoi anche dirglieli in chat.",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary)

            if (onBodyScan != null) androidx.compose.material3.OutlinedButton(
                onClick = onBodyScan, shape = RoundedCornerShape(14.dp), modifier = Modifier.fillMaxWidth(),
            ) { Text("Scansione del corpo: grasso, massa e avatar 3D", color = Orange) }
            body?.let { NeedSection(it) { u -> vm.updateBody(u) } }
            body?.history?.takeIf { it.size >= 2 }?.let { WeightHistory(it) }
        }
    }
}

@Composable
private fun BmiSummary(b: BodyData) {
    val bmi = b.bmi
    if (bmi == null) {
        Surface(shape = RoundedCornerShape(14.dp), color = OrangeSoft) {
            Text("Inserisci peso e altezza per calcolare il BMI.", modifier = Modifier.padding(14.dp))
        }
        return
    }
    val color = bandColor(b.band)
    Surface(shape = RoundedCornerShape(16.dp), color = color.copy(alpha = 0.08f)) {
        Column(Modifier.fillMaxWidth().padding(16.dp)) {
            Row(verticalAlignment = Alignment.Bottom) {
                Text(fmt(bmi), style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.Bold, color = color)
                Spacer(Modifier.padding(start = 8.dp))
                Text(b.category ?: "BMI", style = MaterialTheme.typography.titleMedium, color = color,
                    modifier = Modifier.padding(bottom = 6.dp))
            }
            if (b.category != null) {
                Spacer(Modifier.height(10.dp))
                BmiScale(bmi)
                if (b.healthyMinKg != null && b.healthyMaxKg != null) Text(
                    "Per la tua altezza il normopeso va da ${fmt(b.healthyMinKg)} a ${fmt(b.healthyMaxKg)} kg.",
                    style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 10.dp),
                )
            }
            if (b.note.isNotBlank()) Text(b.note, style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                modifier = Modifier.padding(top = 6.dp))
        }
    }
}

/** Barra colorata con le fasce OMS e un segno sul proprio valore (anima all'apertura). */
@Composable
private fun BmiScale(bmi: Float) {
    val lo = SCALE.first().first
    val hi = SCALE.last().first
    val target = ((bmi - lo) / (hi - lo)).coerceIn(0f, 1f)
    var start by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { start = true }
    val pos by animateFloatAsState(if (start) target else 0f, tween(700), label = "bmi")
    Column {
        Canvas(Modifier.fillMaxWidth().height(22.dp)) {
            val barH = 10.dp.toPx()
            val y = (size.height - barH) / 2
            SCALE.zipWithNext().forEach { (a, b) ->
                val x0 = (a.first - lo) / (hi - lo) * size.width
                val x1 = (b.first - lo) / (hi - lo) * size.width
                drawRoundRect(a.second.copy(alpha = 0.85f), Offset(x0, y), Size(x1 - x0, barH), CornerRadius(3.dp.toPx()))
            }
            val x = pos * size.width
            drawCircle(Color.White, radius = 9.dp.toPx(), center = Offset(x, size.height / 2))
            drawCircle(OrangeDark, radius = 6.dp.toPx(), center = Offset(x, size.height / 2))
        }
        // etichette all'inizio di ogni fascia (pesi = larghezza delle fasce sulla barra 15-40)
        Row(Modifier.fillMaxWidth()) {
            Spacer(Modifier.weight(3.5f))
            listOf("18,5" to 6.5f, "25" to 5f, "30" to 10f).forEach { (label, w) ->
                Text(label, style = MaterialTheme.typography.labelSmall, color = TextSecondary, modifier = Modifier.weight(w))
            }
        }
    }
}

@Composable
private fun WeightHistory(points: List<com.alfred.app.net.WeightPoint>) {
    Text("Andamento del peso", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold,
        modifier = Modifier.padding(top = 8.dp))
    points.takeLast(8).reversed().zipWithNext().forEach { (now, before) ->
        val delta = now.weightKg - before.weightKg
        Row(Modifier.fillMaxWidth().padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(LocalDate.parse(now.date).format(DAY), color = TextSecondary, modifier = Modifier.weight(1f))
            Text("${fmt(now.weightKg)} kg", fontWeight = FontWeight.SemiBold)
            Text(
                when {
                    delta > 0.05f -> "  +${fmt(delta)}"
                    delta < -0.05f -> "  −${fmt(-delta)}"
                    else -> "  ="
                },
                color = TextSecondary, style = MaterialTheme.typography.bodySmall,
            )
        }
        HorizontalDivider(color = OrangeSoft)
    }
}


private val ACTIVITY = listOf(
    "sedentario" to "Sedentaria", "leggero" to "Leggera", "moderato" to "Moderata",
    "intenso" to "Intensa", "molto_intenso" to "Molto intensa",
)
private val GOALS = listOf("dimagrimento" to "Dimagrire", "mantenimento" to "Mantenere", "ipertrofia" to "Massa")

/**
 * Fabbisogno calorico: lo calcola il server con la stessa formula del nutrizionista (Mifflin-St Jeor × attività).
 * È l'obiettivo del giorno quando non c'è un programma alimentare in corso.
 */
@Composable
private fun NeedSection(b: BodyData, onUpdate: (com.alfred.app.net.BodyUpdate) -> Unit) {
    HorizontalDivider(color = OrangeSoft, modifier = Modifier.padding(top = 8.dp))
    Text("Fabbisogno giornaliero", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
    b.need?.let { n ->
        Surface(shape = RoundedCornerShape(14.dp), color = OrangeSoft) {
            Column(Modifier.fillMaxWidth().padding(14.dp)) {
                Row(verticalAlignment = Alignment.Bottom) {
                    Text("${n.targetKcal}", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold,
                        color = OrangeDark)
                    Text(" kcal al giorno", modifier = Modifier.padding(bottom = 4.dp))
                }
                Text("Proteine ${n.proteinG} g · Carboidrati ${n.carbsG} g · Grassi ${n.fatG} g",
                    style = MaterialTheme.typography.bodyMedium)
                Text("Metabolismo basale ${n.bmr} kcal, consumo totale ${n.tdee} kcal (${n.method})",
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary, modifier = Modifier.padding(top = 4.dp))
                n.notes.forEach { Text("• $it", style = MaterialTheme.typography.bodySmall, color = TextSecondary) }
            }
        }
    } ?: Text(
        if ((b.age ?: 99) < 18) "Sotto i 18 anni il fabbisogno va valutato con il pediatra."
        else "Inserisci il peso per calcolare il fabbisogno.",
        style = MaterialTheme.typography.bodyMedium, color = TextSecondary,
    )
    if (b.needMissing.isNotEmpty() && b.need != null) Text(
        "Per un calcolo preciso mancano: ${b.needMissing.joinToString(", ")}.",
        style = MaterialTheme.typography.bodySmall, color = TextSecondary,
    )

    var age by remember(b.age) { mutableStateOf(b.age?.toString().orEmpty()) }
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        listOf("M" to "Uomo", "F" to "Donna").forEach { (code, label) ->
            androidx.compose.material3.FilterChip(
                selected = b.sex == code, onClick = { onUpdate(com.alfred.app.net.BodyUpdate(sex = code)) },
                label = { Text(label) },
                colors = androidx.compose.material3.FilterChipDefaults.filterChipColors(
                    selectedContainerColor = Orange, selectedLabelColor = Color.White),
            )
        }
        OutlinedTextField(
            age, { v -> age = v.filter(Char::isDigit).take(3) }, label = { Text("Età") }, singleLine = true,
            modifier = Modifier.weight(1f),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number,
                imeAction = androidx.compose.ui.text.input.ImeAction.Done),
            keyboardActions = androidx.compose.foundation.text.KeyboardActions(onDone = {
                age.toIntOrNull()?.takeIf { it in 10..110 && it != b.age }?.let { onUpdate(com.alfred.app.net.BodyUpdate(age = it)) }
            }),
        )
    }
    Text("Attività (lavoro + sport)", style = MaterialTheme.typography.labelLarge)
    androidx.compose.foundation.lazy.LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        items(ACTIVITY.size) { i ->
            val (code, label) = ACTIVITY[i]
            androidx.compose.material3.FilterChip(
                selected = b.activityLevel == code,
                onClick = { onUpdate(com.alfred.app.net.BodyUpdate(activityLevel = code)) },
                label = { Text(label) },
                colors = androidx.compose.material3.FilterChipDefaults.filterChipColors(
                    selectedContainerColor = Orange, selectedLabelColor = Color.White),
            )
        }
    }
    Text("Obiettivo", style = MaterialTheme.typography.labelLarge)
    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        GOALS.forEach { (code, label) ->
            androidx.compose.material3.FilterChip(
                selected = (b.goal ?: "mantenimento") == code,
                onClick = { onUpdate(com.alfred.app.net.BodyUpdate(goal = code)) },
                label = { Text(label) },
                colors = androidx.compose.material3.FilterChipDefaults.filterChipColors(
                    selectedContainerColor = Orange, selectedLabelColor = Color.White),
            )
        }
    }
    Text("Se hai un programma alimentare in corso, l'obiettivo del giorno è quello del programma.",
        style = MaterialTheme.typography.bodySmall, color = TextSecondary)
}

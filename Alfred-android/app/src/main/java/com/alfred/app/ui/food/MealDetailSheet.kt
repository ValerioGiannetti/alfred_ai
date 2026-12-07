package com.alfred.app.ui.food

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import androidx.compose.ui.unit.dp
import com.alfred.app.data.MealLog
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Colori fissi dei macronutrienti (stessi nella card del giorno). */
val ProteinColor = Color(0xFF4A90D9)
val CarbsColor = Color(0xFFF2A03D)
val FatColor = Color(0xFF8E6CC9)

private fun g(v: Float?) = v?.let { if (it >= 10) "${it.toInt()} g" else String.format(Locale.ITALIAN, "%.1f g", it) } ?: "–"

/**
 * Dettaglio di un pasto registrato: foto, kcal, macronutrienti (grammi e quota di calorie) e alimenti uno per uno.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MealDetailSheet(meal: MealLog, onDelete: () -> Unit, onDismiss: () -> Unit) {
    val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    var confirmDelete by remember { mutableStateOf(false) }
    val photo = remember(meal.photoPath) {
        meal.photoPath?.let { runCatching { android.graphics.BitmapFactory.decodeFile(it)?.asImageBitmap() }.getOrNull() }
    }
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = sheet, containerColor = Color.White) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp).navigationBarsPadding().padding(bottom = 16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            photo?.let {
                Image(it, "Foto del pasto", contentScale = ContentScale.Crop,
                    modifier = Modifier.fillMaxWidth().height(180.dp).clip(RoundedCornerShape(16.dp)))
            }
            Text(meal.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            Text(
                SimpleDateFormat("EEEE d MMMM · HH:mm", Locale.ITALIAN).format(Date(meal.ts)) +
                    if (meal.plannedItemIndex == null) " · fuori programma" else " · pasto del programma",
                style = MaterialTheme.typography.bodyMedium, color = TextSecondary,
            )

            Row(verticalAlignment = Alignment.Bottom) {
                Text("${meal.kcal}", style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.Bold,
                    color = OrangeDark)
                Text(" kcal", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(bottom = 6.dp))
            }
            MacroBreakdown(meal.protein, meal.carbs, meal.fat)

            if (meal.items.isNotEmpty()) {
                Text("Alimenti", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.padding(top = 6.dp))
                Row(Modifier.fillMaxWidth()) {
                    listOf("" to 2.4f, "kcal" to 1f, "P" to 0.8f, "C" to 0.8f, "G" to 0.8f).forEach { (h, w) ->
                        Text(h, style = MaterialTheme.typography.labelSmall, color = TextSecondary, modifier = Modifier.weight(w))
                    }
                }
                meal.items.forEach { it ->
                    HorizontalDivider(color = OrangeSoft)
                    Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(2.4f)) {
                            Text(it.name, style = MaterialTheme.typography.bodyMedium)
                            it.grams?.let { gr -> Text("$gr g", style = MaterialTheme.typography.labelSmall, color = TextSecondary) }
                        }
                        Text("${it.kcal}", fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                        Text(g(it.protein), style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(0.8f))
                        Text(g(it.carbs), style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(0.8f))
                        Text(g(it.fat), style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(0.8f))
                    }
                }
                val unsure = meal.items.filter { (it.confidence ?: 1f) < 0.6f }
                if (unsure.isNotEmpty()) Text(
                    "Stima meno sicura per: ${unsure.joinToString(", ") { it.name }}.",
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                )
            } else Text("Pasto registrato solo con le calorie: nessun dettaglio degli alimenti.",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary)

            Text("Valori stimati da foto o descrizione: indicativi, non di laboratorio.",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            TextButton(onClick = { confirmDelete = true }) { Text("Elimina pasto", color = Danger) }
        }
    }
    if (confirmDelete) AlertDialog(
        onDismissRequest = { confirmDelete = false },
        title = { Text("Eliminare il pasto?") },
        confirmButton = { TextButton(onClick = { confirmDelete = false; onDelete(); onDismiss() }) {
            Text("Elimina", color = Danger) } },
        dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Annulla") } },
    )
}

/** Barra con la quota di calorie da proteine, carboidrati e grassi (4/4/9 kcal per grammo) e i grammi. */
@Composable
fun MacroBreakdown(protein: Float?, carbs: Float?, fat: Float?, targets: Triple<Int, Int, Int>? = null) {
    val p = (protein ?: 0f) * 4
    val c = (carbs ?: 0f) * 4
    val f = (fat ?: 0f) * 9
    val tot = p + c + f
    if (tot <= 0f) return
    Row(Modifier.fillMaxWidth().height(10.dp).clip(RoundedCornerShape(5.dp))) {
        listOf(p to ProteinColor, c to CarbsColor, f to FatColor).filter { it.first > 0f }.forEach { (v, col) ->
            Box(Modifier.weight(v / tot).height(10.dp).background(col))
        }
    }
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        listOf(
            Triple("Proteine", protein, ProteinColor) to targets?.first,
            Triple("Carboidrati", carbs, CarbsColor) to targets?.second,
            Triple("Grassi", fat, FatColor) to targets?.third,
        ).forEach { (m, target) ->
            val (label, grams, col) = m
            Column {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.width(8.dp).height(8.dp).clip(RoundedCornerShape(2.dp)).background(col))
                    Spacer(Modifier.width(4.dp))
                    Text(label, style = MaterialTheme.typography.labelSmall, color = TextSecondary)
                }
                Text(g(grams) + (target?.let { " / $it g" } ?: ""), style = MaterialTheme.typography.bodyMedium,
                    fontWeight = FontWeight.SemiBold)
                if (targets == null) Text(
                    "${((m.second ?: 0f) * (if (label == "Grassi") 9 else 4) / tot * 100).toInt()}% kcal",
                    style = MaterialTheme.typography.labelSmall, color = TextSecondary,
                )
            }
        }
    }
}

/**
 * Calorie del giorno: consumate su obiettivo (programma, o fabbisogno se non c'è un programma in corso),
 * quanto resta o di quanto si è sopra, macronutrienti dei pasti registrati.
 */
@Composable
fun KcalDayCard(
    consumed: Int,
    target: Int,
    fromPlan: Boolean,
    meals: List<MealLog>,
    macroTargets: Triple<Int, Int, Int>?,
) {
    val over = target in 1 until consumed
    val color = when {
        target <= 0 -> OrangeDark
        over -> Danger
        consumed >= target * 0.9f -> Color(0xFF2E9E5B)
        else -> Orange
    }
    Column(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(OrangeSoft.copy(alpha = 0.6f)).padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Row(verticalAlignment = Alignment.Bottom) {
            Text("$consumed", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold, color = color)
            Text(if (target > 0) " / $target kcal" else " kcal", modifier = Modifier.padding(bottom = 3.dp))
            Spacer(Modifier.weight(1f))
            if (target > 0) Text(
                if (over) "+${consumed - target} oltre" else "ne restano ${target - consumed}",
                style = MaterialTheme.typography.labelLarge, color = if (over) Danger else TextSecondary,
                modifier = Modifier.padding(bottom = 3.dp),
            )
        }
        if (target > 0) {
            androidx.compose.material3.LinearProgressIndicator(
                progress = { (consumed.toFloat() / target).coerceIn(0f, 1f) },
                modifier = Modifier.fillMaxWidth().height(8.dp).clip(RoundedCornerShape(4.dp)),
                color = color, trackColor = Color.White,
            )
            Text(if (fromPlan) "Obiettivo del programma alimentare" else "Obiettivo: il tuo fabbisogno giornaliero",
                style = MaterialTheme.typography.labelSmall, color = TextSecondary)
        } else Text("Inserisci peso e dati in ⚖️ per avere un obiettivo giornaliero.",
            style = MaterialTheme.typography.labelSmall, color = TextSecondary)
        if (meals.any { it.protein != null || it.carbs != null || it.fat != null }) MacroBreakdown(
            meals.mapNotNull { it.protein }.sum(), meals.mapNotNull { it.carbs }.sum(), meals.mapNotNull { it.fat }.sum(),
            macroTargets,
        )
    }
}

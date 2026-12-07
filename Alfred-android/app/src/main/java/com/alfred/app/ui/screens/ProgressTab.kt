package com.alfred.app.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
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
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.LocalFireDepartment
import androidx.compose.material.icons.outlined.TaskAlt
import androidx.compose.material.icons.outlined.Bolt
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.alfred.app.data.ProgressData
import com.alfred.app.data.ProgressStats
import com.alfred.app.net.Domain
import com.alfred.app.ui.components.BarChart
import com.alfred.app.ui.components.LineChart
import com.alfred.app.ui.components.ProgressRing
import com.alfred.app.ui.theme.Divider
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.TextSecondary
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

private val WEEK_LABELS = listOf("L", "M", "M", "G", "V", "S", "D")

/** Scheda "Andamento": aderenza, serie, grafici settimanali e storico. */
@Composable
fun ProgressTab(domain: String, data: ProgressData, onDeleteMeal: (String) -> Unit, needKcal: Int = 0) {
    val nutrition = domain == Domain.NUTRITION
    val today = remember { LocalDate.now() }
    val todayIdx = today.dayOfWeek.value - 1
    val week = remember(data) { ProgressStats.currentWeek(data, domain, today) }
    val streak = remember(data) { ProgressStats.streak(data, domain, today) }
    val doneWeek = remember(data) { ProgressStats.doneWeek(data, domain, today) }
    val weekly = remember(data) { ProgressStats.weeklyAdherence(data, domain, 8, today) }
    val kcalWeek = remember(data, needKcal) { if (nutrition) ProgressStats.kcalWeek(data, today, needKcal) else emptyList() }
    val recentMeals = remember(data) { data.meals.sortedByDescending { it.ts }.take(15) }
    val burned = remember(data) { if (nutrition) emptyList() else ProgressStats.burnedWeek(data, today) }
    val recentWorkouts = remember(data) { data.workouts.sortedByDescending { it.ts }.take(15) }
    val fmtWeek = remember { DateTimeFormatter.ofPattern("d/M", Locale.ITALY) }

    LazyColumn(
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
        modifier = Modifier.fillMaxSize().background(Color(0xFFFCFAF8)),
    ) {
        // ---------- riepilogo ----------
        item {
            ChartCard(null) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    ProgressRing(week, "settimana")
                    Spacer(Modifier.width(18.dp))
                    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        val doneSum = doneWeek.sumOf { it.first }
                        val totSum = doneWeek.take(todayIdx + 1).sumOf { it.second }
                        Stat(Icons.Outlined.LocalFireDepartment, "$streak giorni", "di fila sopra l'80%")
                        Stat(
                            Icons.Outlined.TaskAlt, "$doneSum/$totSum",
                            if (nutrition) "pasti rispettati finora" else "esercizi completati finora",
                        )
                        if (nutrition) {
                            val days = kcalWeek.take(todayIdx + 1).filter { it.consumed > 0 }
                            val avg = if (days.isEmpty()) 0 else days.sumOf { it.consumed } / days.size
                            Stat(Icons.Outlined.Bolt, "$avg kcal", "media al giorno")
                        }
                    }
                }
            }
        }

        // ---------- settimana corrente ----------
        item {
            if (nutrition) {
                ChartCard("Calorie di questa settimana", "Barre: consumate · tratteggio: obiettivo del piano") {
                    BarChart(
                        values = kcalWeek.map { it.consumed.toFloat() },
                        targets = kcalWeek.map { it.target.toFloat() },
                        labels = WEEK_LABELS,
                        highlightIndex = todayIdx,
                    )
                }
            } else {
                ChartCard("Esercizi di questa settimana", "Barre: completati · tratteggio: previsti") {
                    BarChart(
                        values = doneWeek.map { it.first.toFloat() },
                        targets = doneWeek.map { it.second.toFloat() },
                        labels = WEEK_LABELS,
                        highlightIndex = todayIdx,
                    )
                }
            }
        }

        // ---------- calorie bruciate con il coach ----------
        if (!nutrition && burned.any { it > 0 }) item {
            ChartCard("Calorie bruciate", "Sessioni con il coach · totale settimana ${burned.sum()} kcal") {
                BarChart(values = burned.map { it.toFloat() }, labels = WEEK_LABELS, highlightIndex = todayIdx)
            }
        }

        // ---------- trend 8 settimane ----------
        item {
            ChartCard("Aderenza ultime 8 settimane", "Percentuale di ${if (nutrition) "pasti" else "esercizi"} completati") {
                LineChart(
                    points = weekly.map { it.second },
                    labels = weekly.map { it.first.format(fmtWeek) },
                )
            }
        }

        // ---------- sessioni con il coach ----------
        if (!nutrition) {
            item {
                Text("Ultime sessioni con il coach", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                if (recentWorkouts.isEmpty()) Text(
                    "Premi \"Allenati con il coach\" su un esercizio di oggi: Alfred conta le ripetizioni e controlla la postura.",
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                )
            }
            items(recentWorkouts, key = { it.id }) { w -> WorkoutRow(w) }
        }

        // ---------- storico pasti ----------
        if (nutrition) {
            item {
                Text("Ultimi pasti scansionati", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                if (recentMeals.isEmpty()) Text(
                    "Usa \"Scansiona pasto\" per registrare cosa mangi e vedere le calorie reali.",
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                )
            }
            items(recentMeals, key = { it.id }) { meal ->
                Column {
                    if (meal.date != today.toString()) Text(
                        LocalDate.parse(meal.date).format(DateTimeFormatter.ofPattern("EEEE d MMM", Locale.ITALY)),
                        style = MaterialTheme.typography.labelSmall, color = TextSecondary,
                    )
                    MealLogRow(meal, onDelete = { onDeleteMeal(meal.id) })
                }
            }
        }
    }
}

@Composable
private fun ChartCard(title: String?, subtitle: String? = null, content: @Composable () -> Unit) {
    Card(
        shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = Color.White),
        border = BorderStroke(1.dp, Divider),
        elevation = CardDefaults.cardElevation(0.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(16.dp)) {
            title?.let { Text(it, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold) }
            subtitle?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = TextSecondary) }
            if (title != null) Spacer(Modifier.height(14.dp))
            content()
        }
    }
}

@Composable
private fun Stat(icon: ImageVector, value: String, label: String) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = Orange, modifier = Modifier.size(20.dp))
        Spacer(Modifier.width(8.dp))
        Column {
            Text(value, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold, color = OrangeDark)
            Text(label, style = MaterialTheme.typography.labelSmall, color = TextSecondary)
        }
    }
}

@Composable
private fun WorkoutRow(w: com.alfred.app.data.WorkoutLog) {
    Card(
        shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(containerColor = Color.White),
        border = BorderStroke(1.dp, Divider),
        elevation = CardDefaults.cardElevation(0.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(w.title, style = MaterialTheme.typography.bodyLarge, fontWeight = FontWeight.SemiBold)
                    Text(
                        LocalDate.parse(w.date).format(DateTimeFormatter.ofPattern("EEE d MMM", Locale.ITALY)) +
                            " · ${w.sets.size} serie · " +
                            (if (w.sets.any { it.holdSec != null }) "${w.sets.sumOf { it.holdSec ?: 0 }} s" else "${w.totalReps} ripetizioni") +
                            " · ${w.durationSec / 60} min",
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                    )
                }
                Text(
                    w.kcal?.let { "$it kcal" } ?: "…",
                    style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold, color = OrangeDark,
                )
            }
            w.feedback?.let {
                Spacer(Modifier.height(6.dp))
                Text(it, style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

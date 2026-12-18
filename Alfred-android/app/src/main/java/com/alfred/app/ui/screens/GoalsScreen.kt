package com.alfred.app.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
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
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.net.Goal
import com.alfred.app.net.GoalStep
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Obiettivi lunghi (backend: goals.py): quello che Alfred sta seguendo per giorni o settimane.
 * Avanzamento, piano con lo stato dei passi, diario; pausa, riprendi, chiudi, segna come raggiunto.
 * Si creano parlando con Alfred ("segui la pratica del rimborso"): qui ci sono solo esempi da toccare.
 */
@Composable
fun GoalsScreen(vm: MainViewModel, padding: PaddingValues, onAskAlfred: (String) -> Unit) {
    val data by vm.goals.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.requestGoals() }
    val goals = data?.goals.orEmpty()
    val open = goals.filter { it.status in setOf("active", "waiting", "paused") }
    val closed = goals - open.toSet()

    LazyColumn(
        Modifier.fillMaxSize().background(Color(0xFFFCFAF8)).padding(padding),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Text("Obiettivi", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.SemiBold)
            Text("Le cose che Alfred segue per te un passo alla volta. Ti scrive in chat quando c'è una novità; " +
                "email, prenotazioni ed eventi li conferma sempre tu.",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            data?.message?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = Orange) }
        }
        if (data != null && goals.isEmpty()) item { EmptyGoals(onAskAlfred) }
        items(open, key = { it.id }) { GoalCard(it, vm, onAskAlfred) }
        if (closed.isNotEmpty()) {
            item { Text("Chiusi", style = MaterialTheme.typography.titleSmall, color = TextSecondary) }
            items(closed, key = { it.id }) { GoalCard(it, vm, onAskAlfred) }
        }
    }
}

@Composable
private fun EmptyGoals(onAskAlfred: (String) -> Unit) {
    Card(colors = CardDefaults.cardColors(containerColor = Color.White)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Nessun obiettivo per ora.", fontWeight = FontWeight.SemiBold)
            Text("Chiedilo ad Alfred: ti propone un piano a passi e parte solo quando confermi.",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            listOf(
                "Segui la pratica del rimborso del volo",
                "Organizza le vacanze di agosto",
                "Trovami un'auto usata entro marzo",
            ).forEach { ex -> AssistChip(onClick = { onAskAlfred(ex) }, label = { Text(ex) }) }
        }
    }
}

private val day = SimpleDateFormat("d MMM", Locale.ITALIAN)
private fun fmt(sec: Long) = day.format(Date(sec * 1000))

private fun statusLabel(s: String) = when (s) {
    "active" -> "attivo"; "waiting" -> "in attesa"; "paused" -> "in pausa"
    "done" -> "raggiunto"; "cancelled" -> "chiuso"; else -> s
}

private fun stepMark(s: GoalStep) = when (s.status) {
    "done" -> "✓"; "skipped" -> "–"; "running" -> "⟳"; "waiting" -> "⏳"; else -> "○"
}

private fun stepWhen(s: GoalStep): String {
    val base = when (s.status) {
        "waiting" -> if (s.waitKind == "email") "aspetta una mail da ${s.waitValue}" +
            (s.waitUntil?.let { " (fino al ${fmt(it)})" } ?: "")
        else "riprende il ${s.waitUntil?.let { fmt(it) } ?: "?"}"
        "todo" -> "il ${fmt(s.due)}"
        "running" -> "in corso"
        else -> ""
    }
    val every = s.repeatDays?.takeIf { it > 0 && s.status in setOf("todo", "running", "waiting") }
        ?.let { "↻ ogni $it giorni" }
    return listOfNotNull(base.ifEmpty { null }, every).joinToString(" · ")
}

@Composable
private fun GoalCard(g: Goal, vm: MainViewModel, onAskAlfred: (String) -> Unit) {
    var expanded by remember { mutableStateOf(false) }
    var confirmClose by remember { mutableStateOf(false) }
    val closed = g.status in setOf("done", "cancelled")
    Card(
        Modifier.fillMaxWidth().clickable { expanded = !expanded },
        shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(containerColor = if (closed) Color(0xFFF3F1EE) else Color.White),
    ) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("🎯 ${g.title}", fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                Text(statusLabel(g.status), style = MaterialTheme.typography.labelSmall,
                    color = if (g.status == "paused") TextSecondary else Orange,
                    modifier = Modifier.background(OrangeSoft, RoundedCornerShape(8.dp))
                        .padding(horizontal = 8.dp, vertical = 2.dp))
            }
            Text(g.outcome + (g.deadline?.let { " · entro il $it" } ?: ""),
                style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            LinearProgressIndicator(progress = { g.progress / 100f }, modifier = Modifier.fillMaxWidth(), color = Orange)
            val next = g.steps.firstOrNull { it.status in setOf("todo", "waiting", "running") }
            if (next != null && !closed) Text("Prossimo: ${next.title} — ${stepWhen(next)}",
                style = MaterialTheme.typography.bodySmall)
            g.result?.takeIf { closed }?.let { Text(it, style = MaterialTheme.typography.bodySmall) }

            if (expanded) {
                HorizontalDivider(Modifier.padding(vertical = 4.dp))
                Text("Piano", style = MaterialTheme.typography.labelLarge)
                g.steps.forEach { s ->
                    Row {
                        Text(stepMark(s), Modifier.width(22.dp))
                        Column(Modifier.weight(1f)) {
                            Text("${s.idx + 1}. ${s.title}", style = MaterialTheme.typography.bodySmall,
                                fontWeight = if (s.status in setOf("todo", "waiting", "running")) FontWeight.SemiBold
                                else FontWeight.Normal)
                            val sub = listOfNotNull(stepWhen(s).takeIf { it.isNotEmpty() },
                                s.result?.takeIf { it.isNotBlank() }?.take(160))
                            if (sub.isNotEmpty()) Text(sub.joinToString(" · "), style = MaterialTheme.typography.bodySmall,
                                color = TextSecondary)
                        }
                    }
                }
                if (g.log.isNotEmpty()) {
                    Spacer(Modifier.height(4.dp))
                    Text("Diario", style = MaterialTheme.typography.labelLarge)
                    g.log.take(8).forEach { l ->
                        Text("${fmt(l.ts)} · ${l.text.take(200)}", style = MaterialTheme.typography.bodySmall,
                            color = TextSecondary)
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (!closed) {
                        if (g.status == "paused") OutlinedButton(onClick = { vm.goalAction(g.id, "resume") }) { Text("Riprendi") }
                        else OutlinedButton(onClick = { vm.goalAction(g.id, "pause") }) { Text("Pausa") }
                    }
                    TextButton(onClick = { onAskAlfred("Come va l'obiettivo «${g.title}»?") }) { Text("Chiedi ad Alfred") }
                }
                if (!closed) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton(onClick = { vm.goalAction(g.id, "complete") }) { Text("Segna raggiunto", color = Orange) }
                    TextButton(onClick = { confirmClose = true }) { Text("Chiudi", color = TextSecondary) }
                }
            } else {
                Text("Tocca per il piano e il diario", style = MaterialTheme.typography.labelSmall, color = TextSecondary)
            }
        }
    }
    if (confirmClose) AlertDialog(
        onDismissRequest = { confirmClose = false },
        title = { Text("Chiudere l'obiettivo?") },
        text = { Text("Alfred smette di seguirlo. Il diario resta consultabile.") },
        confirmButton = { TextButton(onClick = { confirmClose = false; vm.goalAction(g.id, "cancel") }) { Text("Chiudi") } },
        dismissButton = { TextButton(onClick = { confirmClose = false }) { Text("Annulla") } },
    )
}

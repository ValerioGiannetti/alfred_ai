package com.alfred.app.ui.screens

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Insights
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.net.MonthlyReport
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.reports.ReportSheet
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.TextSecondary
import java.time.LocalDate

/** Resoconti mensili: arrivano da soli il 1° del mese; qui l'archivio e "prepara adesso" per il mese scorso. */
@Composable
fun ReportsScreen(vm: MainViewModel, padding: PaddingValues) {
    val data by vm.reports.collectAsStateWithLifecycle()
    var open by remember { mutableStateOf<MonthlyReport?>(null) }
    var asked by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { vm.requestReports() }
    LaunchedEffect(data) { asked = false }   // resoconto arrivato
    // "nessun dato per quel mese" arriva come avviso e l'elenco non cambia: il pulsante torna attivo da solo
    LaunchedEffect(asked) { if (asked) { kotlinx.coroutines.delay(20_000); asked = false } }

    val lastMonth = LocalDate.now().minusMonths(1).let { "%d-%02d".format(it.year, it.monthValue) }
    val d = data
    Box(Modifier.fillMaxSize().padding(padding)) {
        if (d == null) {
            CircularProgressIndicator(Modifier.align(Alignment.Center), color = Orange)
        } else LazyColumn(
            contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp),
            modifier = Modifier.fillMaxSize(),
        ) {
            item {
                Text("Il 1° di ogni mese nutrizionista, personal trainer e tutor ti scrivono com'è andato il mese " +
                    "appena finito. Scrive solo chi ha dati: pasti, allenamenti o ripassi registrati.",
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            }
            if (d.reports.none { it.month == lastMonth }) item {
                OutlinedButton(onClick = { asked = true; vm.generateReport(lastMonth) }, enabled = !asked,
                    modifier = Modifier.fillMaxWidth()) {
                    Text(if (asked) "Lo sto preparando…" else "Prepara adesso il resoconto del mese scorso")
                }
            }
            if (d.reports.isEmpty()) item {
                Column(Modifier.fillMaxWidth().padding(top = 32.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    Icon(Icons.Outlined.Insights, null, tint = Orange)
                    Text("Nessun resoconto ancora", style = MaterialTheme.typography.titleMedium,
                        modifier = Modifier.padding(top = 6.dp))
                    Text("Il primo arriva il mese prossimo, se registri pasti, allenamenti o ripassi.",
                        color = TextSecondary, textAlign = TextAlign.Center)
                }
            }
            items(d.reports, key = { it.month }) { r ->
                Card(
                    Modifier.fillMaxWidth().clickable { open = r },
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                    elevation = CardDefaults.cardElevation(defaultElevation = 1.dp),
                    shape = RoundedCornerShape(16.dp),
                ) {
                    Column(Modifier.padding(14.dp)) {
                        Text(r.title, fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.titleMedium)
                        Text(r.sections.joinToString("  ·  ") { "${it.emoji} ${it.label}" },
                            style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                        r.sections.flatMap { it.stats }.take(3).takeIf { it.isNotEmpty() }?.let { stats ->
                            Text(stats.joinToString("  ·  ") { "${it.value} ${it.label}" },
                                style = MaterialTheme.typography.labelMedium, color = Orange,
                                modifier = Modifier.padding(top = 4.dp))
                        }
                    }
                }
            }
        }
    }
    open?.let { ReportSheet(it, onDismiss = { open = null }) }
}

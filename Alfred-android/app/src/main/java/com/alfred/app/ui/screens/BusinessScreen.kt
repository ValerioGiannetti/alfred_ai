package com.alfred.app.ui.screens

import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.BusinessCenter
import androidx.compose.material.icons.outlined.CloudDone
import androidx.compose.material.icons.outlined.CloudUpload
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.PictureAsPdf
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.AssistChipDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.data.AppSettings
import com.alfred.app.net.BusinessPlan
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.components.MarkdownText
import com.alfred.app.ui.components.ModelFiles
import com.alfred.app.ui.components.openFile
import com.alfred.app.ui.components.shareFile
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.TextSecondary
import kotlinx.coroutines.launch
import java.text.NumberFormat
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Piani di business salvati dall'esperto Business (salva_piano_business): le tabelle le calcola il server, qui si
 * leggono comode, si apre o si condivide il PDF, si copia su Drive (Alfred › Business) e si eliminano.
 */
@Composable
fun BusinessScreen(vm: MainViewModel, padding: PaddingValues, onAskAlfred: (String) -> Unit) {
    val list by vm.businessPlans.collectAsStateWithLifecycle()
    val open by vm.openBusiness.collectAsStateWithLifecycle()
    val settings by vm.settings.collectAsStateWithLifecycle()
    val pdf = rememberBusinessPdfAction(settings)
    var confirmDelete by remember { mutableStateOf<BusinessPlan?>(null) }

    val income by vm.income.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.requestBusinessPlans(); vm.requestIncome() }

    Box(Modifier.fillMaxSize().padding(padding)) {
        val l = list
        when {
            l == null -> CircularProgressIndicator(Modifier.align(Alignment.Center), color = Orange)
            else -> LazyColumn(
                Modifier.fillMaxSize(),
                contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 96.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                item(key = "income") { IncomeCard(income, onAskAlfred) }
                if (l.isEmpty()) item(key = "empty") {
                    Column(
                        Modifier.fillMaxWidth().padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Icon(Icons.Outlined.BusinessCenter, null, tint = Orange, modifier = Modifier.size(48.dp))
                        Spacer(Modifier.size(10.dp))
                        Text("Nessun piano salvato", style = MaterialTheme.typography.titleMedium)
                        Text("Racconta un'idea ad Alfred: fa i conti, cerca i concorrenti e salva qui il piano, " +
                            "con il PDF.", color = TextSecondary, style = MaterialTheme.typography.bodyMedium,
                            modifier = Modifier.padding(top = 6.dp))
                    }
                }
                items(l, key = { it.id }) { b ->
                    BusinessRow(b, onOpen = { vm.showBusiness(b.id) }, onPdf = { pdf(b, false) },
                        onDelete = { confirmDelete = b })
                }
            }
        }
        ExtendedFloatingActionButton(
            onClick = { onAskAlfred("Ho un'idea di business: ") }, containerColor = Orange, contentColor = Color.White,
            icon = { Icon(Icons.Outlined.Add, null) }, text = { Text("Nuova idea") },
            modifier = Modifier.align(Alignment.BottomEnd).padding(16.dp),
        )
    }

    open?.let { b ->
        BusinessSheet(b, onDismiss = { vm.closeBusiness() }, onPdf = { pdf(b, false) }, onShare = { pdf(b, true) },
            onDrive = { vm.businessOp(b.id, "drive") })
    }
    confirmDelete?.let { b ->
        AlertDialog(
            onDismissRequest = { confirmDelete = null },
            title = { Text("Eliminare il piano?") },
            text = { Text("«${b.title}», versione ${b.version}. Se l'hai copiato su Drive, la copia resta.") },
            confirmButton = {
                TextButton(onClick = { vm.businessOp(b.id, "delete"); confirmDelete = null }) {
                    Text("Elimina", color = Danger)
                }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = null }) { Text("Annulla") } },
        )
    }
}

private val DATE = SimpleDateFormat("d MMM yyyy", Locale.ITALIAN)
private val EUR = NumberFormat.getCurrencyInstance(Locale.ITALY).apply { maximumFractionDigits = 0 }

private fun BusinessPlan.figures(): List<String> = listOf(
    "Cassa ${EUR.format(cash)}",
    payback?.let { "rientro al mese $it" } ?: "rientro oltre l'orizzonte",
    breakEven?.let { "pareggio ${"%.1f".format(Locale.ITALY, it).removeSuffix(",0")}/mese" } ?: "nessun pareggio",
)

@Composable
private fun BusinessRow(b: BusinessPlan, onOpen: () -> Unit, onPdf: () -> Unit, onDelete: () -> Unit) {
    Card(
        Modifier.fillMaxWidth().clickable(onClick = onOpen),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        elevation = CardDefaults.cardElevation(1.dp),
    ) {
        Column(Modifier.padding(start = 14.dp, end = 4.dp, top = 12.dp, bottom = 10.dp)) {
            Row(verticalAlignment = Alignment.Top) {
                Column(Modifier.weight(1f)) {
                    Text(b.title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold,
                        maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(listOfNotNull("v${b.version}", DATE.format(Date(b.created)),
                        if (b.onDrive) "su Drive" else null).joinToString(" · "),
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                }
                IconButton(onClick = onPdf) { Icon(Icons.Outlined.PictureAsPdf, "PDF", tint = Orange) }
                IconButton(onClick = onDelete) { Icon(Icons.Outlined.DeleteOutline, "Elimina", tint = TextSecondary) }
            }
            Text(b.figures().joinToString(" · "), style = MaterialTheme.typography.bodyMedium,
                modifier = Modifier.padding(top = 4.dp, end = 10.dp))
        }
    }
}

/** Il piano completo: cifre chiave in alto, poi sintesi e tabelle (scorrono in orizzontale se larghe). */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun BusinessSheet(b: BusinessPlan, onDismiss: () -> Unit, onPdf: () -> Unit, onShare: () -> Unit, onDrive: () -> Unit) {
    val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = sheet, containerColor = Color.White) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp).navigationBarsPadding().padding(bottom = 24.dp),
        ) {
            Row(Modifier.horizontalScroll(rememberScrollState()).padding(bottom = 10.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AssistChip(onClick = onPdf, label = { Text("PDF") },
                    leadingIcon = { Icon(Icons.Outlined.PictureAsPdf, null, tint = Orange) })
                AssistChip(onClick = onShare, label = { Text("Condividi") },
                    leadingIcon = { Icon(Icons.Outlined.Share, null, tint = Orange) })
                AssistChip(onClick = onDrive, label = { Text(if (b.onDrive) "Di nuovo su Drive" else "Salva su Drive") },
                    leadingIcon = {
                        Icon(if (b.onDrive) Icons.Outlined.CloudDone else Icons.Outlined.CloudUpload, null, tint = Orange)
                    },
                    colors = AssistChipDefaults.assistChipColors())
            }
            Text(b.figures().joinToString(" · "), style = MaterialTheme.typography.labelLarge, color = OrangeDark,
                modifier = Modifier.padding(bottom = 10.dp))
            HorizontalDivider(Modifier.padding(bottom = 12.dp))
            val md = b.markdown
            if (md == null) Box(Modifier.fillMaxWidth().padding(24.dp), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = Orange)
            } else MarkdownText(md, accent = OrangeDark)
            Text("Per cambiare un'ipotesi chiedi in chat: Alfred rifà i conti e salva la versione successiva.",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary, modifier = Modifier.padding(top = 16.dp))
        }
    }
}

/** Card in chat: piano appena salvato. Toccandola si apre; «PDF» lo scarica e lo apre. */
@Composable
fun BusinessBubble(b: BusinessPlan, onOpen: () -> Unit, onPdf: () -> Unit) {
    Column(Modifier.clickable(onClick = onOpen).padding(vertical = 2.dp)) {
        Text("📄 Piano salvato: ${b.title}", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
        Text("Versione ${b.version} · " + b.figures().joinToString(" · "), style = MaterialTheme.typography.bodyMedium,
            modifier = Modifier.padding(top = 2.dp))
        Row(Modifier.padding(top = 2.dp), verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = onOpen) { Text("Apri", color = OrangeDark) }
            TextButton(onClick = onPdf) { Text("PDF", color = OrangeDark) }
        }
    }
}

/** Scarica il PDF del piano dal server e lo apre (o lo condivide). */
@Composable
fun rememberBusinessPdfAction(settings: AppSettings?): (BusinessPlan, Boolean) -> Unit {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    return { b, share ->
        val s = settings
        if (s != null) scope.launch {
            val f = ModelFiles.downloadBusinessPdf(context, s, b)
            if (f == null) android.widget.Toast.makeText(context, "PDF non disponibile", android.widget.Toast.LENGTH_SHORT).show()
            else if (share) shareFile(context, f, "piano-${b.project}-v${b.version}.pdf", "application/pdf", b.title)
            else openFile(context, f, "application/pdf")
        }
    }
}

/** Seconda entrata (backend side_income.py): idea scelta, incassi del mese rispetto all'obiettivo, classifica. */
@Composable
private fun IncomeCard(data: com.alfred.app.net.IncomeData?, onAskAlfred: (String) -> Unit) {
    Card(
        Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFFFFF6EE)),
    ) {
        Column(Modifier.padding(14.dp)) {
            Text("Seconda entrata", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold,
                color = OrangeDark)
            val p = data?.profile
            if (p == null) {
                Text("Alfred ti propone idee adatte alle tue competenze e al tuo tempo, con i conti fatti, e ti " +
                    "segue mese per mese.", style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.padding(top = 4.dp))
                TextButton(onClick = { onAskAlfred("Aiutami a trovare una seconda entrata") }) {
                    Text("Inizia", color = OrangeDark)
                }
                return@Column
            }
            val chosen = data.ideas.firstOrNull { it.status == "scelta" }
            val month = data.months.lastOrNull()
            if (chosen != null) {
                Text(chosen.title, style = MaterialTheme.typography.bodyLarge, fontWeight = FontWeight.Medium,
                    modifier = Modifier.padding(top = 4.dp))
            }
            val amount = month?.amount ?: 0.0
            Text("Ultimo mese registrato: ${EUR.format(amount)} su ${EUR.format(p.goalMonth)}" +
                (month?.takeIf { it.hours > 0 }?.let { " · ${EUR.format(it.amount / it.hours)}/ora" } ?: ""),
                style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 4.dp))
            androidx.compose.material3.LinearProgressIndicator(
                progress = { (amount / p.goalMonth).toFloat().coerceIn(0f, 1f) },
                color = Orange, trackColor = Color(0xFFF1E4D8),
                modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp),
            )
            if (data.verdict.isNotBlank()) {
                Text(data.verdict, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            }
            if (chosen == null && data.ideas.isNotEmpty()) {
                Text("Idee in classifica", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 8.dp))
                data.ideas.take(5).forEach { i ->
                    Text("${i.score} · ${i.title} — ${EUR.format(i.monthly)}/mese, ${EUR.format(i.eurHour)}/ora" +
                        (i.weeksToFirst?.let { ", primo incasso in ${"%.0f".format(it)} sett." } ?: ""),
                        style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 2.dp))
                }
            }
            Row {
                TextButton(onClick = { onAskAlfred("Ho incassato ") }) { Text("Registra un incasso", color = OrangeDark) }
                TextButton(onClick = { onAskAlfred("Come sta andando la mia seconda entrata?") }) {
                    Text("Andamento", color = OrangeDark)
                }
            }
        }
    }
}

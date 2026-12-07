package com.alfred.app.ui.screens

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedContent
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
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.ExpandLess
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material.icons.outlined.PlayCircle
import androidx.compose.material.icons.outlined.RadioButtonUnchecked
import androidx.compose.material.icons.outlined.School
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.net.StudyCard
import com.alfred.app.net.StudyCardItem
import com.alfred.app.net.StudyPath
import com.alfred.app.net.StudyTopic
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Online
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale

/**
 * Studio: i percorsi creati dal Tutor (tappe e schede) e il ripasso a schede del giorno.
 * I percorsi si creano parlando col Tutor; qui si ripassa, si segnano le tappe e si archivia.
 */
@Composable
fun StudyScreen(vm: MainViewModel, padding: PaddingValues, onAskAlfred: (String) -> Unit) {
    val data by vm.study.collectAsStateWithLifecycle()
    // sessione di ripasso: copia delle schede di oggi (filtrate per percorso se scelto)
    var session by remember { mutableStateOf<List<StudyCard>?>(null) }

    LaunchedEffect(Unit) { vm.requestStudy() }

    Box(Modifier.fillMaxSize().padding(padding)) {
        val d = data
        when {
            session != null -> {
                BackHandler { session = null; vm.requestStudy() }
                ReviewSession(
                    cards = session!!,
                    onAnswer = { card, correct, last -> vm.studyReview(card, correct, finished = last) },
                    onDelete = { card -> vm.studyDeleteCard(card.id) },
                    onClose = { session = null; vm.requestStudy() },
                )
            }
            d == null -> CircularProgressIndicator(Modifier.align(Alignment.Center), color = Orange)
            d.paths.isEmpty() -> EmptyStudy(onAskAlfred)
            else -> LazyColumn(
                Modifier.fillMaxSize(),
                contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 96.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                if (d.due.isNotEmpty()) item(key = "due") {
                    DueBanner(d.due.size, d.paths.count { it.due > 0 }) { session = d.due }
                }
                items(d.paths, key = { it.id }) { p ->
                    PathCard(
                        p,
                        onReview = { session = d.due.filter { it.pathId == p.id } },
                        onTopic = { idx, status -> vm.studyTopic(p, idx, status) },
                        onAsk = onAskAlfred,
                        onArchive = { vm.studyArchive(p) },
                        onDelete = { vm.studyDeletePath(p) },
                        onDeleteTopic = { idx -> vm.studyDeleteTopic(p, idx) },
                        onDeleteCard = { id -> vm.studyDeleteCard(id) },
                    )
                }
            }
        }
        if (session == null && data != null) ExtendedFloatingActionButton(
            onClick = { onAskAlfred("Voglio iniziare un nuovo percorso di studio") },
            containerColor = Orange, contentColor = Color.White,
            icon = { Icon(Icons.Outlined.Add, null) }, text = { Text("Nuovo percorso") },
            modifier = Modifier.align(Alignment.BottomEnd).padding(16.dp),
        )
    }
}

@Composable
private fun DueBanner(cards: Int, paths: Int, onStart: () -> Unit) {
    Card(colors = CardDefaults.cardColors(containerColor = Orange), shape = RoundedCornerShape(18.dp)) {
        Row(Modifier.fillMaxWidth().padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Ripasso di oggi", color = Color.White, fontWeight = FontWeight.Bold,
                    style = MaterialTheme.typography.titleMedium)
                Text("$cards schede" + if (paths > 1) " da $paths percorsi" else "", color = Color.White.copy(alpha = 0.9f))
            }
            Button(onClick = onStart, colors = ButtonDefaults.buttonColors(containerColor = Color.White, contentColor = Orange)) {
                Text("Inizia")
            }
        }
    }
}

@Composable
private fun PathCard(
    p: StudyPath,
    onReview: () -> Unit,
    onTopic: (Int, String) -> Unit,
    onAsk: (String) -> Unit,
    onArchive: () -> Unit,
    onDelete: () -> Unit,
    onDeleteTopic: (Int) -> Unit,
    onDeleteCard: (Long) -> Unit,
) {
    var open by rememberSaveable(p.id) { mutableStateOf(false) }
    var showCards by rememberSaveable(p.id) { mutableStateOf(false) }
    var menu by remember { mutableStateOf(false) }
    var confirmArchive by remember { mutableStateOf(false) }
    var confirmDelete by remember { mutableStateOf(false) }
    var topicToDelete by remember { mutableStateOf<StudyTopic?>(null) }
    val done = p.topics.count { it.status == "done" }
    val current = p.topics.firstOrNull { it.status == "doing" }
    Card(colors = CardDefaults.cardColors(containerColor = OrangeSoft), shape = RoundedCornerShape(18.dp)) {
        Column(Modifier.fillMaxWidth().padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(p.subject, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                    val sub = listOfNotNull(p.learner?.let { "per $it" }, p.goal, p.level).joinToString(" · ")
                    if (sub.isNotBlank()) Text(sub, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                }
                Box {
                    IconButton(onClick = { menu = true }) { Icon(Icons.Outlined.ExpandMore, "Altro") }
                    DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                        DropdownMenuItem(text = { Text("Chiedi al Tutor") }, onClick = {
                            menu = false; onAsk("Andiamo avanti con il percorso di ${p.subject}" +
                                (current?.let { ": spiegami \"${it.title}\"" } ?: ""))
                        })
                        DropdownMenuItem(text = { Text("Nuove schede") }, onClick = {
                            menu = false; onAsk("Preparami nuove schede di ripasso per ${p.subject}" +
                                (current?.let { " sulla tappa \"${it.title}\"" } ?: ""))
                        })
                        DropdownMenuItem(text = { Text("Archivia percorso") },
                            onClick = { menu = false; confirmArchive = true })
                        DropdownMenuItem(text = { Text("Elimina percorso", color = Danger) },
                            leadingIcon = { Icon(Icons.Outlined.DeleteOutline, null, tint = Danger) },
                            onClick = { menu = false; confirmDelete = true })
                    }
                }
            }
            Spacer(Modifier.height(10.dp))
            LinearProgressIndicator(
                progress = { if (p.topics.isEmpty()) 0f else done.toFloat() / p.topics.size },
                modifier = Modifier.fillMaxWidth(), color = Orange, trackColor = Color.White,
            )
            Text(
                "Tappe $done/${p.topics.size} · schede imparate ${p.cardsKnown}/${p.cards}" + nextReview(p),
                style = MaterialTheme.typography.labelMedium, color = TextSecondary, modifier = Modifier.padding(top = 4.dp),
            )
            current?.let {
                Text("In corso: ${it.title}", style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium,
                    modifier = Modifier.padding(top = 6.dp))
            }
            Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically) {
                if (p.due > 0) Button(onClick = onReview, colors = ButtonDefaults.buttonColors(containerColor = Orange)) {
                    Text("Ripassa ${p.due}")
                }
                TextButton(onClick = { open = !open }) {
                    Text(if (open) "Nascondi tappe" else "Tappe", color = Orange)
                    Icon(if (open) Icons.Outlined.ExpandLess else Icons.Outlined.ExpandMore, null, tint = Orange)
                }
                if (p.cardList.isNotEmpty()) TextButton(onClick = { showCards = !showCards }) {
                    Text(if (showCards) "Nascondi schede" else "Schede (${p.cardList.size})", color = Orange)
                }
            }
            if (open) p.topics.forEach { t ->
                TopicRow(t.idx, t.title, t.status, onStatus = { onTopic(t.idx, it) }, onDelete = { topicToDelete = t })
            }
            if (showCards) p.cardList.forEach { c -> CardRow(c) { onDeleteCard(c.id) } }
        }
    }
    if (confirmArchive) AlertDialog(
        onDismissRequest = { confirmArchive = false },
        title = { Text("Archiviare ${p.subject}?") },
        text = { Text("Non comparirà più qui né nei ripassi del briefing.") },
        confirmButton = { TextButton(onClick = { confirmArchive = false; onArchive() }) { Text("Archivia", color = Danger) } },
        dismissButton = { TextButton(onClick = { confirmArchive = false }) { Text("Annulla") } },
    )
    if (confirmDelete) AlertDialog(
        onDismissRequest = { confirmDelete = false },
        title = { Text("Eliminare ${p.subject}?") },
        text = { Text("Si cancellano per sempre ${p.topics.size} tappe e ${p.cards} schede con i progressi del ripasso. " +
            "Per metterlo solo in pausa usa \"Archivia\".") },
        confirmButton = { TextButton(onClick = { confirmDelete = false; onDelete() }) { Text("Elimina", color = Danger) } },
        dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Annulla") } },
    )
    topicToDelete?.let { t ->
        AlertDialog(
            onDismissRequest = { topicToDelete = null },
            title = { Text("Eliminare la tappa?") },
            text = { Text("\"${t.title}\" sparisce dal percorso e le tappe successive scalano di un posto. " +
                "Le schede restano.") },
            confirmButton = { TextButton(onClick = { topicToDelete = null; onDeleteTopic(t.idx) }) {
                Text("Elimina", color = Danger) } },
            dismissButton = { TextButton(onClick = { topicToDelete = null }) { Text("Annulla") } },
        )
    }
}

/** Una scheda nell'elenco del percorso: il cestino la elimina subito (è una sola domanda, si rifà al volo). */
@Composable
private fun CardRow(c: StudyCardItem, onDelete: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(c.front, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
            Text(c.back, style = MaterialTheme.typography.bodySmall, color = TextSecondary, maxLines = 2)
        }
        IconButton(onClick = onDelete) { Icon(Icons.Outlined.DeleteOutline, "Elimina scheda", tint = TextSecondary) }
    }
}

private fun nextReview(p: StudyPath): String {
    if (p.due > 0) return ""
    val d = p.nextReview?.let { runCatching { LocalDate.parse(it) }.getOrNull() } ?: return ""
    val days = ChronoUnit.DAYS.between(LocalDate.now(), d)
    return " · prossimo ripasso " + when (days) {
        1L -> "domani"
        in 2..6 -> "tra $days giorni"
        else -> d.format(DateTimeFormatter.ofPattern("d MMM", Locale.ITALIAN))
    }
}

@Composable
private fun TopicRow(idx: Int, title: String, status: String, onStatus: (String) -> Unit, onDelete: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    Box {
        Row(
            Modifier.fillMaxWidth().clickable { menu = true }.padding(vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(
                when (status) { "done" -> Icons.Outlined.CheckCircle; "doing" -> Icons.Outlined.PlayCircle
                    else -> Icons.Outlined.RadioButtonUnchecked },
                null, tint = when (status) { "done" -> Online; "doing" -> Orange; else -> TextSecondary },
                modifier = Modifier.size(20.dp),
            )
            Spacer(Modifier.width(10.dp))
            Text("$idx. $title", style = MaterialTheme.typography.bodyMedium,
                color = if (status == "done") TextSecondary else Color.Unspecified)
        }
        DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
            listOf("done" to "Fatta", "doing" to "In corso", "todo" to "Da fare").filter { it.first != status }.forEach { (s, l) ->
                DropdownMenuItem(text = { Text(l) }, onClick = { menu = false; onStatus(s) })
            }
            DropdownMenuItem(text = { Text("Elimina tappa", color = Danger) },
                leadingIcon = { Icon(Icons.Outlined.DeleteOutline, null, tint = Danger) },
                onClick = { menu = false; onDelete() })
        }
    }
}

// ------------------------------------------------------------------------------------- ripasso a schede
@Composable
private fun ReviewSession(
    cards: List<StudyCard>,
    onAnswer: (StudyCard, Boolean, Boolean) -> Unit,
    onDelete: (StudyCard) -> Unit,
    onClose: () -> Unit,
) {
    var index by rememberSaveable { mutableIntStateOf(0) }
    var revealed by rememberSaveable { mutableStateOf(false) }
    val results = remember { mutableStateListOf<Boolean>() }
    var removed by rememberSaveable { mutableIntStateOf(0) }

    Column(Modifier.fillMaxSize().padding(20.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(if (index < cards.size) "Scheda ${index + 1} di ${cards.size}" else "Ripasso finito",
                style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
            IconButton(onClick = onClose) { Icon(Icons.Outlined.Close, "Esci") }
        }
        LinearProgressIndicator(progress = { index.toFloat() / cards.size.coerceAtLeast(1) },
            modifier = Modifier.fillMaxWidth(), color = Orange, trackColor = OrangeSoft)
        Spacer(Modifier.height(24.dp))

        if (index >= cards.size) {
            val ok = results.count { it }
            val total = cards.size - removed
            Column(Modifier.fillMaxWidth().weight(1f), horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center) {
                Text(if (ok == total) "🎉" else "💪", style = MaterialTheme.typography.displayMedium)
                Text("$ok su $total", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
                Text(
                    if (ok == total) "Tutte giuste: ci rivediamo tra qualche giorno."
                    else "Quelle sbagliate tornano domani, le altre più avanti.",
                    color = TextSecondary, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 8.dp),
                )
                Spacer(Modifier.height(24.dp))
                Button(onClick = onClose, colors = ButtonDefaults.buttonColors(containerColor = Orange)) { Text("Fine") }
            }
            return@Column
        }

        val card = cards[index]
        Card(
            Modifier.fillMaxWidth().weight(1f).clickable(enabled = !revealed) { revealed = true },
            colors = CardDefaults.cardColors(containerColor = Color.White),
            elevation = CardDefaults.cardElevation(defaultElevation = 3.dp),
            shape = RoundedCornerShape(20.dp),
        ) {
            Column(
                Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(24.dp),
                verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text(card.subject, color = Orange, style = MaterialTheme.typography.labelLarge)
                Spacer(Modifier.height(12.dp))
                Text(card.front, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold,
                    textAlign = TextAlign.Center)
                AnimatedContent(targetState = revealed, label = "risposta") { shown ->
                    if (shown) Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Spacer(Modifier.height(20.dp))
                        Box(Modifier.heightIn(min = 1.dp).fillMaxWidth().background(OrangeSoft, RoundedCornerShape(12.dp))
                            .padding(16.dp)) {
                            Text(card.back, style = MaterialTheme.typography.bodyLarge, textAlign = TextAlign.Center,
                                modifier = Modifier.fillMaxWidth())
                        }
                    } else Text("Pensa alla risposta, poi tocca per vederla", color = TextSecondary,
                        style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 20.dp))
                }
            }
        }
        // scheda sbagliata o inutile: si elimina e si passa alla prossima (non conta nel punteggio)
        TextButton(
            onClick = {
                onDelete(card)
                removed++
                index++
                revealed = false
            },
            modifier = Modifier.align(Alignment.CenterHorizontally),
        ) {
            Icon(Icons.Outlined.DeleteOutline, null, tint = TextSecondary, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(4.dp))
            Text("Elimina questa scheda", color = TextSecondary)
        }
        if (!revealed) {
            Button(onClick = { revealed = true }, modifier = Modifier.fillMaxWidth(),
                colors = ButtonDefaults.buttonColors(containerColor = Orange)) { Text("Mostra la risposta") }
        } else Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            fun answer(correct: Boolean) {
                results += correct
                onAnswer(card, correct, index == cards.lastIndex)
                index++
                revealed = false
            }
            OutlinedButton(onClick = { answer(false) }, modifier = Modifier.weight(1f)) {
                Text("Non la sapevo", color = Danger)
            }
            Button(onClick = { answer(true) }, modifier = Modifier.weight(1f),
                colors = ButtonDefaults.buttonColors(containerColor = Online)) { Text("La sapevo") }
        }
    }
}

@Composable
private fun EmptyStudy(onAskAlfred: (String) -> Unit) {
    Column(Modifier.fillMaxSize().padding(32.dp), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center) {
        Box(Modifier.size(72.dp).background(OrangeSoft, RoundedCornerShape(36.dp)), contentAlignment = Alignment.Center) {
            Icon(Icons.Outlined.School, null, tint = Orange, modifier = Modifier.size(36.dp))
        }
        Spacer(Modifier.height(16.dp))
        Text("Nessun percorso di studio", style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(4.dp))
        Text("Di' al Tutor cosa vuoi imparare (o cosa studia tuo figlio): prepara le tappe e le schede di ripasso.",
            style = MaterialTheme.typography.bodyMedium, color = TextSecondary, textAlign = TextAlign.Center)
        Spacer(Modifier.height(16.dp))
        AssistChip(
            onClick = { onAskAlfred("Voglio iniziare un percorso di studio") },
            label = { Text("Inizia con il Tutor") },
            leadingIcon = { Icon(Icons.AutoMirrored.Outlined.Chat, null, Modifier.size(18.dp)) },
        )
    }
}

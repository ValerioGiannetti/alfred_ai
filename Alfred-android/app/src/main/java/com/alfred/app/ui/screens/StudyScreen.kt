package com.alfred.app.ui.screens

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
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
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.automirrored.outlined.MenuBook
import androidx.compose.material.icons.outlined.PictureAsPdf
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
import com.alfred.app.net.StudyPdf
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
    val session by vm.studySession.collectAsStateWithLifecycle()
    val report by vm.studyReport.collectAsStateWithLifecycle()
    val settings by vm.settings.collectAsStateWithLifecycle()
    val pdfAction = rememberPdfAction(settings)
    var choose by remember { mutableStateOf<StudyPath?>(null) }

    LaunchedEffect(Unit) { vm.requestStudy() }

    Box(Modifier.fillMaxSize().padding(padding)) {
        val d = data
        val s = session
        when {
            s != null -> {
                BackHandler { vm.closeStudySession() }
                StudySessionScreen(
                    session = s,
                    report = report,
                    onAnswer = { item, correct -> vm.studyAnswer(s.sessionId, item, correct) },
                    onFinish = { vm.studyFinish(s.sessionId) },
                    onClose = { vm.closeStudySession() },
                    onAsk = { vm.closeStudySession(); onAskAlfred(it) },
                    onRetryErrors = { vm.studyStart(s.pathId, "errori") },
                )
            }
            d == null -> CircularProgressIndicator(Modifier.align(Alignment.Center), color = Orange)
            d.paths.isEmpty() -> EmptyStudy(onAskAlfred)
            else -> LazyColumn(
                Modifier.fillMaxSize(),
                contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 96.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                val dueAll = d.paths.sumOf { it.due + it.exDue }
                if (dueAll > 0) item(key = "due") {
                    DueBanner(dueAll, d.paths.count { it.due + it.exDue > 0 }) { vm.studyStart(null, "oggi") }
                }
                items(d.paths, key = { it.id }) { p ->
                    PathCard(
                        p,
                        onReview = { choose = p },
                        onToday = { vm.studyStart(p.id, "oggi") },
                        onTopic = { idx, status -> vm.studyTopic(p, idx, status) },
                        onAsk = onAskAlfred,
                        onPdf = { kind, solutions -> pdfAction(StudyPdf(p.id, kind, solutions,
                            title = (if (kind == "corso") "Corso: " else "Esercizi: ") + p.subject), false) },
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
    choose?.let { p ->
        ReviewModeDialog(p, data?.modes ?: emptyMap(),
            onStart = { mode, topics -> choose = null; vm.studyStart(p.id, mode, topics) },
            onDismiss = { choose = null })
    }
}

@Composable
private fun DueBanner(cards: Int, paths: Int, onStart: () -> Unit) {
    Card(colors = CardDefaults.cardColors(containerColor = Orange), shape = RoundedCornerShape(18.dp)) {
        Row(Modifier.fillMaxWidth().padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Ripasso di oggi", color = Color.White, fontWeight = FontWeight.Bold,
                    style = MaterialTheme.typography.titleMedium)
                Text("$cards tra schede ed esercizi" + if (paths > 1) " da $paths percorsi" else "",
                    color = Color.White.copy(alpha = 0.9f))
            }
            Button(onClick = onStart, colors = ButtonDefaults.buttonColors(containerColor = Color.White, contentColor = Orange)) {
                Text("Inizia")
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PathCard(
    p: StudyPath,
    onReview: () -> Unit,
    onToday: () -> Unit,
    onTopic: (Int, String) -> Unit,
    onAsk: (String) -> Unit,
    onPdf: (kind: String, solutions: Boolean) -> Unit,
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
    var lessonOf by remember { mutableStateOf<StudyTopic?>(null) }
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
                        DropdownMenuItem(text = { Text("Scheda di esercizi e quiz") }, onClick = {
                            menu = false; onAsk("Preparami una scheda di esercizi e quiz per ${p.subject}" +
                                (current?.let { " sulla tappa \"${it.title}\"" } ?: ""))
                        })
                        DropdownMenuItem(text = { Text("Scrivi le lezioni mancanti") }, onClick = {
                            menu = false; onAsk("Scrivi le lezioni mancanti del percorso di ${p.subject}, così il PDF " +
                                "del corso è completo")
                        })
                        DropdownMenuItem(text = { Text("PDF del corso") },
                            leadingIcon = { Icon(Icons.Outlined.PictureAsPdf, null) },
                            onClick = { menu = false; onPdf("corso", true) })
                        if (p.quizzes + p.exercises > 0) {
                            DropdownMenuItem(text = { Text("PDF esercizi con soluzioni") },
                                leadingIcon = { Icon(Icons.Outlined.PictureAsPdf, null) },
                                onClick = { menu = false; onPdf("esercizi", true) })
                            DropdownMenuItem(text = { Text("PDF esercizi senza soluzioni") },
                                leadingIcon = { Icon(Icons.Outlined.PictureAsPdf, null) },
                                onClick = { menu = false; onPdf("esercizi", false) })
                        }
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
                "Tappe $done/${p.topics.size} · schede imparate ${p.cardsKnown}/${p.cards}" +
                    (if (p.quizzes + p.exercises > 0) " · ${p.quizzes} quiz, ${p.exercises} esercizi" else "") + nextReview(p),
                style = MaterialTheme.typography.labelMedium, color = TextSecondary, modifier = Modifier.padding(top = 4.dp),
            )
            p.sessions.firstOrNull()?.let { last ->
                Text("Ultimo ripasso (${MODE_NAMES[last.mode] ?: last.mode}): ${last.correct}/${last.total}" +
                    (last.grade?.let { " · voto " + "%.1f".format(it).replace('.', ',') } ?: ""),
                    style = MaterialTheme.typography.labelMedium, color = TextSecondary)
            }
            current?.let {
                Text("In corso: ${it.title}", style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium,
                    modifier = Modifier.padding(top = 6.dp))
            }
            FlowRow(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (p.due + p.exDue > 0) Button(onClick = onToday, colors = ButtonDefaults.buttonColors(containerColor = Orange)) {
                    Text("Oggi ${p.due + p.exDue}")
                }
                OutlinedButton(onClick = onReview) { Text("Ripasso", color = Orange) }
                TextButton(onClick = { open = !open }) {
                    Text(if (open) "Nascondi tappe" else "Tappe", color = Orange)
                    Icon(if (open) Icons.Outlined.ExpandLess else Icons.Outlined.ExpandMore, null, tint = Orange)
                }
                if (p.cardList.isNotEmpty()) TextButton(onClick = { showCards = !showCards }) {
                    Text(if (showCards) "Nascondi schede" else "Schede (${p.cardList.size})", color = Orange)
                }
            }
            if (open) p.topics.forEach { t ->
                TopicRow(t.idx, t.title, t.status, onStatus = { onTopic(t.idx, it) }, onDelete = { topicToDelete = t },
                    onLesson = if (p.lessons.any { it.topicIdx == t.idx }) ({ lessonOf = t }) else null,
                    onResume = {
                        // si riparte da questa tappa: in corso sulla scheda, e il Tutor la spiega in chat
                        if (t.status != "doing") onTopic(t.idx, "doing")
                        onAsk("Riprendiamo il percorso \"${p.subject}\" dalla tappa ${t.idx}: \"${t.title}\". " +
                            "Spiegamela dall'inizio e alla fine fammi qualche domanda per vedere se ho capito.")
                    })
            }
            if (showCards) p.cardList.forEach { c -> CardRow(c) { onDeleteCard(c.id) } }
        }
    }
    lessonOf?.let { t ->
        p.lessons.firstOrNull { it.topicIdx == t.idx }?.let { l ->
            LessonDialog("${t.idx}. ${t.title}", l) { lessonOf = null }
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
private fun TopicRow(
    idx: Int, title: String, status: String, onStatus: (String) -> Unit, onDelete: () -> Unit,
    onLesson: (() -> Unit)? = null,
    onResume: (() -> Unit)? = null,
) {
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
            Text("$idx. $title", style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f),
                color = if (status == "done") TextSecondary else Color.Unspecified)
            if (onLesson != null) TextButton(onClick = onLesson) {
                Icon(Icons.AutoMirrored.Outlined.MenuBook, null, tint = Orange, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(4.dp))
                Text("Lezione", color = Orange)
            }
        }
        DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
            if (onResume != null) DropdownMenuItem(text = { Text("Riprendi da qui", color = Orange) },
                leadingIcon = { Icon(Icons.Outlined.PlayCircle, null, tint = Orange) },
                onClick = { menu = false; onResume() })
            if (onLesson != null) DropdownMenuItem(text = { Text("Leggi la lezione") }, onClick = { menu = false; onLesson() })
            listOf("done" to "Fatta", "doing" to "In corso", "todo" to "Da fare").filter { it.first != status }.forEach { (s, l) ->
                DropdownMenuItem(text = { Text(l) }, onClick = { menu = false; onStatus(s) })
            }
            DropdownMenuItem(text = { Text("Elimina tappa", color = Danger) },
                leadingIcon = { Icon(Icons.Outlined.DeleteOutline, null, tint = Danger) },
                onClick = { menu = false; onDelete() })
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

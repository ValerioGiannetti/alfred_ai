package com.alfred.app.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.PictureAsPdf
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material.icons.outlined.Timer
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import com.alfred.app.data.AppSettings
import com.alfred.app.net.StudyItem
import com.alfred.app.net.StudyLesson
import com.alfred.app.net.StudyPath
import com.alfred.app.net.StudyPdf
import com.alfred.app.net.StudyReport
import com.alfred.app.net.StudySession
import com.alfred.app.ui.components.ModelFiles
import com.alfred.app.ui.components.openFile
import com.alfred.app.ui.components.shareFile
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Online
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private const val LETTERS = "ABCDEF"

/** Nomi brevi delle modalità (le descrizioni arrivano dal server in StudyData.modes). */
val MODE_NAMES = linkedMapOf(
    "oggi" to "Di oggi",
    "tutto" to "Tutto il percorso",
    "errori" to "Solo gli errori",
    "esame" to "Simulazione d'esame",
)

/** Scelta della modalità di ripasso, con le tappe da includere. */
@Composable
fun ReviewModeDialog(
    p: StudyPath,
    descriptions: Map<String, String>,
    onStart: (mode: String, topics: List<Int>) -> Unit,
    onDismiss: () -> Unit,
) {
    var mode by remember { mutableStateOf(if (p.due + p.exDue > 0) "oggi" else "tutto") }
    val chosen = remember { mutableStateListOf<Int>() }
    val counts = mapOf(
        "oggi" to p.due + p.exDue,
        "tutto" to p.cards + p.quizzes + p.exercises,
        "errori" to p.exWrong,
        "esame" to p.quizzes + p.exercises,
    )
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Ripasso: ${p.subject}") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                MODE_NAMES.forEach { (key, name) ->
                    val n = counts[key] ?: 0
                    Row(Modifier.fillMaxWidth().clickable(enabled = n > 0 || key == "errori") { mode = key }
                        .padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                        RadioButton(selected = mode == key, onClick = { mode = key }, enabled = n > 0 || key == "errori")
                        Column(Modifier.weight(1f)) {
                            Text(name + if (key != "errori") " ($n)" else "", fontWeight = FontWeight.Medium,
                                color = if (n > 0 || key == "errori") Color.Unspecified else TextSecondary)
                            descriptions[key]?.let {
                                Text(it.replaceFirstChar { c -> c.uppercase() }, style = MaterialTheme.typography.bodySmall,
                                    color = TextSecondary)
                            }
                        }
                    }
                }
                if (mode == "tutto" || mode == "esame") {
                    Spacer(Modifier.height(8.dp))
                    Text("Tappe (nessuna scelta = tutte)", style = MaterialTheme.typography.labelLarge)
                    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        p.topics.forEach { t ->
                            FilterChip(selected = t.idx in chosen,
                                onClick = { if (t.idx in chosen) chosen.remove(t.idx) else chosen.add(t.idx) },
                                label = { Text("${t.idx}. ${t.title}", maxLines = 1) },
                                colors = FilterChipDefaults.filterChipColors(selectedContainerColor = OrangeSoft))
                        }
                    }
                }
                if (mode == "esame" && (counts["esame"] ?: 0) == 0) Text(
                    "Per l'esame servono quiz o esercizi: chiedi al Tutor una scheda di esercizi.",
                    style = MaterialTheme.typography.bodySmall, color = Danger, modifier = Modifier.padding(top = 8.dp))
            }
        },
        confirmButton = {
            TextButton(onClick = { onStart(mode, if (mode == "tutto" || mode == "esame") chosen.toList() else emptyList()) },
                enabled = mode == "errori" || (counts[mode] ?: 0) > 0) { Text("Inizia", color = Orange) }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Annulla") } },
    )
}

/**
 * La sessione di ripasso: schede (mostra la risposta → la sapevo/non la sapevo), quiz a scelta multipla ed esercizi
 * aperti (scrivi, guarda la soluzione, giudica). All'esame i quiz non dicono subito se è giusto e c'è il tempo.
 */
@Composable
fun StudySessionScreen(
    session: StudySession,
    report: StudyReport?,
    onAnswer: (StudyItem, Boolean) -> Unit,
    onFinish: () -> Unit,
    onClose: () -> Unit,
    onAsk: (String) -> Unit,
    onRetryErrors: () -> Unit,
) {
    val exam = session.mode == "esame"
    var index by remember(session.sessionId) { mutableIntStateOf(0) }
    var finished by remember(session.sessionId) { mutableStateOf(false) }
    var left by remember(session.sessionId) { mutableIntStateOf(session.timeLimitS ?: 0) }
    var confirmExit by remember { mutableStateOf(false) }
    val items = session.items

    fun next() {
        index++
        if (index >= items.size && !finished) { finished = true; onFinish() }
    }
    if (exam && !finished) LaunchedEffect(session.sessionId) {
        while (left > 0 && !finished) { delay(1000); left-- }
        if (!finished) { finished = true; onFinish() }     // tempo scaduto: le domande saltate contano come errori
    }

    Column(Modifier.fillMaxSize().padding(20.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(MODE_NAMES[session.mode] ?: "Ripasso", style = MaterialTheme.typography.titleMedium)
                if (!finished && items.isNotEmpty()) Text("Domanda ${minOf(index + 1, items.size)} di ${items.size}",
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            }
            if (exam && !finished) Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.Timer, null, tint = if (left < 60) Danger else Orange, modifier = Modifier.size(18.dp))
                Text(" %d:%02d".format(left / 60, left % 60), color = if (left < 60) Danger else Orange,
                    fontWeight = FontWeight.SemiBold)
            }
            IconButton(onClick = { if (finished || index == 0) onClose() else confirmExit = true }) {
                Icon(Icons.Outlined.Close, "Esci")
            }
        }
        LinearProgressIndicator(progress = { if (items.isEmpty()) 1f else index.toFloat() / items.size },
            modifier = Modifier.fillMaxWidth(), color = Orange, trackColor = OrangeSoft)
        Spacer(Modifier.height(16.dp))
        when {
            items.isEmpty() -> EmptySession(session.mode, onClose)
            finished -> if (report == null) Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = Orange)
            } else ReportView(report, onClose, onAsk, onRetryErrors)
            else -> {
                val item = items[index]
                when (item.type) {
                    "card" -> CardItem(item) { ok -> onAnswer(item, ok); next() }
                    "quiz" -> QuizItem(item, exam) { ok -> onAnswer(item, ok); next() }
                    else -> OpenItem(item, onAsk) { ok -> onAnswer(item, ok); next() }
                }
            }
        }
    }
    if (confirmExit) AlertDialog(
        onDismissRequest = { confirmExit = false },
        title = { Text("Interrompere il ripasso?") },
        text = { Text("Le risposte date finora sono salvate. Vuoi vedere il risultato o uscire e basta?") },
        confirmButton = { TextButton(onClick = { confirmExit = false; finished = true; onFinish() }) { Text("Vedi risultato") } },
        dismissButton = { TextButton(onClick = { confirmExit = false; onClose() }) { Text("Esci") } },
    )
}

@Composable
private fun QuestionCard(subject: String, kind: String, text: String, content: @Composable () -> Unit) {
    Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = Color.White),
        elevation = CardDefaults.cardElevation(defaultElevation = 3.dp), shape = RoundedCornerShape(20.dp)) {
        Column(Modifier.padding(20.dp)) {
            Text("$subject · $kind", color = Orange, style = MaterialTheme.typography.labelLarge)
            Spacer(Modifier.height(10.dp))
            Text(text, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(14.dp))
            content()
        }
    }
}

@Composable
private fun CardItem(q: StudyItem, onDone: (Boolean) -> Unit) {
    var shown by remember(q.id) { mutableStateOf(false) }
    Column(Modifier.verticalScroll(rememberScrollState())) {
        QuestionCard(q.subject, "scheda", q.front.orEmpty()) {
            if (shown) Box(Modifier.fillMaxWidth().background(OrangeSoft, RoundedCornerShape(12.dp)).padding(14.dp)) {
                Text(q.back.orEmpty(), style = MaterialTheme.typography.bodyLarge)
            } else Text("Pensa alla risposta, poi guardala", color = TextSecondary, style = MaterialTheme.typography.bodySmall)
        }
        Spacer(Modifier.height(16.dp))
        if (!shown) Button(onClick = { shown = true }, Modifier.fillMaxWidth(),
            colors = ButtonDefaults.buttonColors(containerColor = Orange)) { Text("Mostra la risposta") }
        else Judge(onDone, "Non la sapevo", "La sapevo")
    }
}

@Composable
private fun QuizItem(q: StudyItem, exam: Boolean, onDone: (Boolean) -> Unit) {
    var picked by remember(q.id) { mutableStateOf<Int?>(null) }
    var checked by remember(q.id) { mutableStateOf(false) }
    val right = q.answerIndex ?: 0
    Column(Modifier.verticalScroll(rememberScrollState())) {
        QuestionCard(q.subject, "quiz", q.question.orEmpty()) {
            (q.options ?: emptyList()).forEachIndexed { i, o ->
                val color = when {
                    !checked -> if (picked == i) Orange else Color(0xFFDDDDDD)
                    i == right -> Online
                    i == picked -> Danger
                    else -> Color(0xFFDDDDDD)
                }
                Row(Modifier.fillMaxWidth().padding(vertical = 4.dp)
                    .border(BorderStroke(if (picked == i || (checked && i == right)) 2.dp else 1.dp, color),
                        RoundedCornerShape(12.dp))
                    .clickable(enabled = !checked) { picked = i }.padding(12.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Text("${LETTERS.getOrElse(i) { '?' }}", fontWeight = FontWeight.Bold, color = color,
                        modifier = Modifier.width(24.dp))
                    Text(o, Modifier.weight(1f))
                    if (checked && i == right) Icon(Icons.Outlined.CheckCircle, null, tint = Online)
                }
            }
            if (checked) {
                Spacer(Modifier.height(8.dp))
                Text(if (picked == right) "Giusto!" else "Risposta giusta: ${LETTERS.getOrElse(right) { '?' }}",
                    fontWeight = FontWeight.SemiBold, color = if (picked == right) Online else Danger)
                q.explanation?.let { e -> Text(e, style = MaterialTheme.typography.bodyMedium, color = TextSecondary) }
            }
        }
        Spacer(Modifier.height(16.dp))
        when {
            picked == null -> Text("Scegli una risposta", color = TextSecondary, modifier = Modifier.align(Alignment.CenterHorizontally))
            exam -> Button(onClick = { onDone(picked == right) }, Modifier.fillMaxWidth(),       // esame: niente esito subito
                colors = ButtonDefaults.buttonColors(containerColor = Orange)) { Text("Avanti") }
            !checked -> Button(onClick = { checked = true }, Modifier.fillMaxWidth(),
                colors = ButtonDefaults.buttonColors(containerColor = Orange)) { Text("Controlla") }
            else -> Button(onClick = { onDone(picked == right) }, Modifier.fillMaxWidth(),
                colors = ButtonDefaults.buttonColors(containerColor = Orange)) { Text("Avanti") }
        }
    }
}

@Composable
private fun OpenItem(q: StudyItem, onAsk: (String) -> Unit, onDone: (Boolean) -> Unit) {
    var answer by remember(q.id) { mutableStateOf("") }
    var shown by remember(q.id) { mutableStateOf(false) }
    val diff = when (q.difficulty) { 1 -> "facile"; 3 -> "difficile"; else -> "medio" }
    Column(Modifier.verticalScroll(rememberScrollState())) {
        QuestionCard(q.subject, "esercizio $diff", q.question.orEmpty()) {
            OutlinedTextField(value = answer, onValueChange = { answer = it }, enabled = !shown,
                label = { Text("La tua risposta (facoltativa)") }, modifier = Modifier.fillMaxWidth(), minLines = 3)
            if (shown) {
                Spacer(Modifier.height(10.dp))
                Text("Soluzione", fontWeight = FontWeight.SemiBold)
                Box(Modifier.fillMaxWidth().background(OrangeSoft, RoundedCornerShape(12.dp)).padding(12.dp)) {
                    MiniMarkdown(q.solution.orEmpty())
                }
                q.explanation?.let { e -> Text(e, style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                    modifier = Modifier.padding(top = 6.dp)) }
                if (answer.isNotBlank()) TextButton(onClick = {
                    onAsk("Correggimi questo esercizio.\nEsercizio: ${q.question}\nLa mia risposta: $answer")
                }) { Text("Fammi correggere dal Tutor", color = Orange) }
            }
        }
        Spacer(Modifier.height(16.dp))
        if (!shown) Button(onClick = { shown = true }, Modifier.fillMaxWidth(),
            colors = ButtonDefaults.buttonColors(containerColor = Orange)) { Text("Mostra la soluzione") }
        else Judge(onDone, "Sbagliato", "Giusto")
    }
}

@Composable
private fun Judge(onDone: (Boolean) -> Unit, no: String, yes: String) {
    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        OutlinedButton(onClick = { onDone(false) }, modifier = Modifier.weight(1f)) { Text(no, color = Danger) }
        Button(onClick = { onDone(true) }, modifier = Modifier.weight(1f),
            colors = ButtonDefaults.buttonColors(containerColor = Online)) { Text(yes) }
    }
}

@Composable
private fun EmptySession(mode: String, onClose: () -> Unit) {
    Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
        Text(when (mode) {
            "errori" -> "Nessun errore da ripassare: ottimo!"
            "oggi" -> "Niente da ripassare oggi."
            else -> "Ancora nessuna domanda: chiedi al Tutor schede ed esercizi."
        }, textAlign = TextAlign.Center)
        Spacer(Modifier.height(16.dp))
        Button(onClick = onClose, colors = ButtonDefaults.buttonColors(containerColor = Orange)) { Text("Chiudi") }
    }
}

@Composable
private fun ReportView(r: StudyReport, onClose: () -> Unit, onAsk: (String) -> Unit, onRetryErrors: () -> Unit) {
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()), horizontalAlignment = Alignment.CenterHorizontally) {
        Text(if (r.percent >= 90) "🎉" else if (r.percent >= 60) "👍" else "💪", style = MaterialTheme.typography.displayMedium)
        Text(r.grade?.let { "Voto %.1f".format(it).replace('.', ',') } ?: "${r.correct} su ${r.total}",
            style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
        Text("${r.correct} giuste su ${r.total} (${r.percent}%)" +
            if (r.unanswered > 0) " · ${r.unanswered} senza risposta" else "", color = TextSecondary)
        Spacer(Modifier.height(16.dp))
        r.topics.forEach { t ->
            Row(Modifier.fillMaxWidth().padding(vertical = 3.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(t.title, Modifier.weight(1f), maxLines = 1)
                LinearProgressIndicator(progress = { if (t.total == 0) 0f else t.correct.toFloat() / t.total },
                    modifier = Modifier.width(90.dp), color = if (t.total > 0 && t.correct * 10 >= t.total * 7) Online else Danger,
                    trackColor = OrangeSoft)
                Text("  ${t.correct}/${t.total}", style = MaterialTheme.typography.bodySmall)
            }
        }
        if (r.weak.isNotEmpty()) {
            Spacer(Modifier.height(16.dp))
            Text("Da ripassare", fontWeight = FontWeight.SemiBold, modifier = Modifier.fillMaxWidth())
            r.weak.forEach { w ->
                Card(Modifier.fillMaxWidth().padding(vertical = 4.dp), colors = CardDefaults.cardColors(containerColor = OrangeSoft)) {
                    Column(Modifier.padding(12.dp)) {
                        Text(w.title, fontWeight = FontWeight.Medium)
                        if (w.keyPoints.isEmpty()) Text("Nessuna lezione salvata per questa tappa.",
                            style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                        w.keyPoints.forEach { k -> Text("• $k", style = MaterialTheme.typography.bodyMedium) }
                        TextButton(onClick = { onAsk("Rispiegami \"${w.title}\": nel ripasso ho sbagliato ${w.total - w.correct} " +
                            "domande su ${w.total}. Poi fammi qualche esercizio nuovo.") }) { Text("Rispiegamelo", color = Orange) }
                    }
                }
            }
        }
        Spacer(Modifier.height(16.dp))
        if (r.correct < r.total) OutlinedButton(onClick = onRetryErrors, Modifier.fillMaxWidth()) {
            Text("Ripassa gli errori", color = Orange)
        }
        Button(onClick = onClose, Modifier.fillMaxWidth(), colors = ButtonDefaults.buttonColors(containerColor = Orange)) {
            Text("Fine")
        }
    }
}

/** Lezione di una tappa: testo del Tutor, punti chiave e fonti. */
@Composable
fun LessonDialog(title: String, lesson: StudyLesson, onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                SelectionContainer { MiniMarkdown(lesson.body) }
                if (lesson.keyPoints.isNotEmpty()) {
                    Spacer(Modifier.height(10.dp))
                    Column(Modifier.fillMaxWidth().background(OrangeSoft, RoundedCornerShape(12.dp)).padding(12.dp)) {
                        Text("Punti chiave", fontWeight = FontWeight.SemiBold)
                        lesson.keyPoints.forEach { Text("• $it", style = MaterialTheme.typography.bodyMedium) }
                    }
                }
                if (lesson.sources.isNotEmpty()) {
                    Spacer(Modifier.height(8.dp))
                    Text("Fonti", style = MaterialTheme.typography.labelLarge)
                    lesson.sources.forEach { Text(it, style = MaterialTheme.typography.bodySmall, color = TextSecondary) }
                }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("Chiudi", color = Orange) } },
    )
}

/** Markdown essenziale: titoli, elenchi, **grassetto**, *corsivo*, `codice` e blocchi ```. */
@Composable
fun MiniMarkdown(md: String) {
    val lines = md.replace("\r", "").split("\n")
    var inCode = false
    val code = StringBuilder()
    Column {
        lines.forEach { raw ->
            val s = raw.trim()
            if (s.startsWith("```")) {
                if (inCode) {
                    Text(code.toString().trimEnd(), fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall,
                        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)
                            .background(Color(0xFFF4F4F4), RoundedCornerShape(8.dp)).padding(8.dp)
                            .horizontalScroll(rememberScrollState()))
                    code.clear()
                }
                inCode = !inCode
                return@forEach
            }
            if (inCode) { code.append(raw).append('\n'); return@forEach }
            when {
                s.startsWith("#") -> Text(inlineMd(s.trimStart('#').trim()), fontWeight = FontWeight.Bold,
                    style = MaterialTheme.typography.titleSmall, modifier = Modifier.padding(top = 6.dp, bottom = 2.dp))
                s.startsWith("- ") || s.startsWith("* ") -> Text(inlineMd("• " + s.drop(2)),
                    style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(start = 8.dp))
                s.isEmpty() -> Spacer(Modifier.height(6.dp))
                else -> Text(inlineMd(s), style = MaterialTheme.typography.bodyMedium)
            }
        }
        if (inCode && code.isNotEmpty()) Text(code.toString(), fontFamily = FontFamily.Monospace,
            style = MaterialTheme.typography.bodySmall)
    }
}

private fun inlineMd(s: String) = buildAnnotatedString {
    var i = 0
    while (i < s.length) {
        when {
            s.startsWith("**", i) && s.indexOf("**", i + 2) > 0 -> {
                val e = s.indexOf("**", i + 2)
                withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append(s.substring(i + 2, e)) }
                i = e + 2
            }
            s[i] == '`' && s.indexOf('`', i + 1) > 0 -> {
                val e = s.indexOf('`', i + 1)
                withStyle(SpanStyle(fontFamily = FontFamily.Monospace, background = Color(0xFFF1F1F1))) {
                    append(s.substring(i + 1, e))
                }
                i = e + 1
            }
            s[i] == '*' && s.indexOf('*', i + 1) > i + 1 -> {
                val e = s.indexOf('*', i + 1)
                withStyle(SpanStyle(fontStyle = FontStyle.Italic)) { append(s.substring(i + 1, e)) }
                i = e + 1
            }
            else -> { append(s[i]); i++ }
        }
    }
}

/** Scarica il PDF dello Studio e lo apre o lo condivide. */
@Composable
fun rememberPdfAction(settings: AppSettings?): (StudyPdf, Boolean) -> Unit {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    return { pdf, share ->
        val s = settings
        if (s != null) scope.launch {
            val f = ModelFiles.downloadStudyPdf(context, s, pdf)
            if (f == null) android.widget.Toast.makeText(context, "PDF non disponibile", android.widget.Toast.LENGTH_SHORT).show()
            else if (share) shareFile(context, f, f.name.substringBeforeLast('-') + ".pdf", "application/pdf", pdf.title)
            else openFile(context, f, "application/pdf")
        }
    }
}

/** Card in chat: il Tutor ha preparato un PDF. */
@Composable
fun StudyPdfCard(pdf: StudyPdf, onOpen: () -> Unit, onShare: () -> Unit, onDismiss: () -> Unit, modifier: Modifier = Modifier) {
    Card(modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(containerColor = OrangeSoft)) {
        Row(Modifier.padding(start = 12.dp, end = 4.dp, top = 6.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Outlined.PictureAsPdf, null, tint = Orange, modifier = Modifier.size(22.dp))
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text(pdf.title.ifBlank { "PDF dello Studio" }, fontWeight = FontWeight.SemiBold, maxLines = 1,
                    style = MaterialTheme.typography.bodyMedium)
                Text(if (pdf.kind == "corso") "Dispensa del corso" else if (pdf.solutions) "Esercizi con soluzioni"
                    else "Esercizi senza soluzioni", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            }
            TextButton(onClick = onOpen) { Text("Apri", color = Orange) }
            IconButton(onClick = onShare) { Icon(Icons.Outlined.Share, "Condividi", tint = Orange) }
            IconButton(onClick = onDismiss) { Icon(Icons.Outlined.Close, "Chiudi", modifier = Modifier.size(18.dp)) }
        }
    }
}

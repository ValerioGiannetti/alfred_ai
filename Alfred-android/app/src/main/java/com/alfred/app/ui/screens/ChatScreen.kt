package com.alfred.app.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Done
import androidx.compose.material.icons.filled.DoneAll
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.ThumbDown
import androidx.compose.material.icons.filled.ThumbUp
import androidx.compose.material.icons.outlined.ThumbDown
import androidx.compose.material.icons.outlined.ThumbUp
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material.icons.outlined.SmartToy
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.data.ChatMessage
import com.alfred.app.data.MsgStatus
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.components.BubbleShape
import com.alfred.app.ui.components.EmptyState
import com.alfred.app.ui.theme.ChatBackground
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeLight
import com.alfred.app.ui.theme.TextSecondary
import com.alfred.app.voice.ListenState
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale
import kotlinx.coroutines.launch
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.material.icons.outlined.PhotoCamera

@OptIn(ExperimentalLayoutApi::class, ExperimentalFoundationApi::class)
@Composable
fun ChatScreen(vm: MainViewModel, padding: PaddingValues, onPushToTalk: () -> Unit) {
    val messages by vm.messages.collectAsStateWithLifecycle()
    val cookbook by vm.recipes.collectAsStateWithLifecycle()
    val hasOlder by vm.hasOlderMessages.collectAsStateWithLifecycle()
    var openRecipe by remember { mutableStateOf<com.alfred.app.net.RecipeData?>(null) }
    var openReport by remember { mutableStateOf<com.alfred.app.net.MonthlyReport?>(null) }
    var askWhy by remember { mutableStateOf<ChatMessage?>(null) }
    val openResearch by vm.openResearch.collectAsStateWithLifecycle()
    openResearch?.let { r ->
        ResearchSheet(r, onDismiss = { vm.closeResearch() }, onSave = { vm.researchOp(r.id, "save") })
    }
    val openBusiness by vm.openBusiness.collectAsStateWithLifecycle()
    val businessPdf = rememberBusinessPdfAction(vm.settings.collectAsStateWithLifecycle().value)
    openBusiness?.let { b ->
        BusinessSheet(b, onDismiss = { vm.closeBusiness() }, onPdf = { businessPdf(b, false) },
            onShare = { businessPdf(b, true) }, onDrive = { vm.businessOp(b.id, "drive") })
    }
    askWhy?.let { m ->
        // chiuso toccando fuori o con "indietro": il 👎 vale lo stesso, senza commento
        WhyDialog(onDismiss = { vm.rateMessage(m.id, -1); askWhy = null },
            onSend = { why -> vm.rateMessage(m.id, -1, why); askWhy = null })
    }
    openReport?.let { com.alfred.app.ui.reports.ReportSheet(it, onDismiss = { openReport = null }) }
    LaunchedEffect(openRecipe != null) { if (openRecipe != null) vm.requestRecipes() }
    openRecipe?.let { opened ->
        // stato aggiornato dal ricettario (salvata o no) se la ricetta c'è ancora
        val live = cookbook?.let { (it.saved + it.recent).firstOrNull { x -> x.id == opened.id } } ?: opened
        com.alfred.app.ui.food.RecipeSheet(
            com.alfred.app.data.RecipeState.Ready(live), onDismiss = { openRecipe = null },
            actions = live.id?.let { id ->
                com.alfred.app.ui.food.RecipeActions(
                    onToggleSave = { vm.recipeOp(if (live.saved) "unsave" else "save", id) },
                    onShopping = { vm.recipeOp("to_shopping", id) },
                )
            },
        )
    }
    val typing by vm.typing.collectAsStateWithLifecycle()
    val listen by vm.listenState.collectAsStateWithLifecycle()
    val partial by vm.partialSpeech.collectAsStateWithLifecycle()
    val settings by vm.settings.collectAsStateWithLifecycle()
    val userName = settings?.userName.orEmpty()
    val listState = rememberLazyListState()

    // reverseLayout: l'indice 0 è in basso → nuovi messaggi sempre visibili
    LaunchedEffect(messages.size, typing) {
        if (messages.isNotEmpty()) listState.animateScrollToItem(0)
    }

    Column(
        Modifier
            .fillMaxSize()
            .background(ChatBackground)
            .padding(padding)
            .consumeWindowInsets(padding)
            .imePadding()
    ) {
        val threads by vm.threads.collectAsStateWithLifecycle()
        com.alfred.app.ui.components.ResumeCard(
            threads,
            onResume = { t -> vm.sendChat("Riprendiamo: ${t.title}") },
            onClose = { t, op -> vm.closeThread(t.id, op) },
            modifier = Modifier.padding(start = 10.dp, end = 10.dp, top = 8.dp),
        )
        Box(Modifier.weight(1f).fillMaxWidth()) {
            if (messages.isEmpty() && typing == null) {
                EmptyState(
                    icon = Icons.Outlined.SmartToy,
                    title = if (userName.isBlank()) "Ciao, sono Alfred" else "Ciao $userName, sono Alfred",
                    message = "Scrivimi qui oppure di' \"Alfred\" e parlami: inoltro la richiesta all'agent giusto.",
                )
                if (hasOlder) Box(Modifier.align(Alignment.TopCenter)) { OlderButton { vm.loadOlderMessages() } }
            } else {
                val reversed = messages.asReversed()
                LazyColumn(
                    state = listState,
                    reverseLayout = true,
                    contentPadding = PaddingValues(vertical = 8.dp),
                    modifier = Modifier.fillMaxSize(),
                ) {
                    if (typing != null) item(key = "typing") { TypingBubble() }
                    itemsIndexed(reversed, key = { _, m -> m.id }) { i, msg ->
                        val older = reversed.getOrNull(i + 1)
                        // ts = 0: messaggio ripreso dal server senza orario → niente separatore di giorno
                        val newDay = msg.ts > 0 && (older == null || older.ts == 0L || !sameDay(older.ts, msg.ts))
                        val showTail = older == null || older.fromMe != msg.fromMe || newDay
                        Column(Modifier.animateItem()) {
                            if (newDay) DayChip(msg.ts)
                            MessageBubble(msg, showTail, onAnswer = { ok -> vm.answerSuggestion(msg.id, ok) },
                                onOpenRecipe = { openRecipe = it }, onOpenReport = { openReport = it },
                                onOpenResearch = { vm.showResearch(it.id) },
                                onOpenBusiness = { vm.showBusiness(it.id) },
                                onBusinessPdf = { businessPdf(it, false) },
                                onRate = { r ->
                                    if (r == -1 && msg.rating != -1) askWhy = msg   // 👎: chiedi cosa non andava
                                    else vm.rateMessage(msg.id, r)
                                })
                        }
                    }
                    // reverseLayout: l'ultimo item sta in cima, sopra il messaggio più vecchio
                    if (hasOlder) item(key = "older") { OlderButton { vm.loadOlderMessages() } }
                }
            }
        }

        // azioni fatte da sole grazie a un'autorizzazione permanente: si possono annullare da qui
        val autoDone by vm.autoDone.collectAsStateWithLifecycle()
        autoDone.forEach { a ->
            com.alfred.app.ui.components.AutoDoneCard(a, onUndo = { vm.autonomyUndo(a.logId) },
                onDismiss = { vm.dismissAutoDone(a.logId) },
                modifier = Modifier.padding(horizontal = 10.dp, vertical = 3.dp))
        }

        // il Tutor ha preparato il PDF del corso o una scheda di esercizi
        val studyPdfs by vm.studyPdfs.collectAsStateWithLifecycle()
        val pdfAction = rememberPdfAction(settings)
        studyPdfs.forEach { pdf ->
            StudyPdfCard(pdf, onOpen = { pdfAction(pdf, false) }, onShare = { pdfAction(pdf, true) },
                onDismiss = { vm.dismissStudyPdf(pdf) }, modifier = Modifier.padding(horizontal = 10.dp, vertical = 3.dp))
        }

        // l'Officina sta costruendo un modello 3D: ologramma "in costruzione", poi apertura del modello
        val cad by vm.cadBuild.collectAsStateWithLifecycle()
        val projectsData by vm.projects.collectAsStateWithLifecycle()
        var openCad by remember { mutableStateOf<Pair<com.alfred.app.net.Project, com.alfred.app.net.ProjectModel>?>(null) }
        // "Guarda l'ologramma" toccato prima che arrivasse l'elenco aggiornato dei progetti: si apre appena c'è
        var waitOpen by remember { mutableStateOf<Pair<Long, Long>?>(null) }
        fun findCad(projectId: Long, cadId: Long) = projectsData?.projects?.firstOrNull { it.id == projectId }
            ?.let { p -> p.models.firstOrNull { it.id == cadId }?.let { p to it } }
        LaunchedEffect(projectsData, waitOpen) {
            val (pid, cid) = waitOpen ?: return@LaunchedEffect
            findCad(pid, cid)?.let { openCad = it; waitOpen = null; vm.dismissCadBuild() }
        }
        AnimatedVisibility(visible = cad != null, enter = fadeIn(), exit = fadeOut()) {
            cad?.let { c ->
                val cid = c.cadId
                com.alfred.app.ui.components.CadBuildCard(c,
                    onOpen = if (cid == null) null else { {
                        val found = findCad(c.projectId, cid)
                        if (found != null) { openCad = found; vm.dismissCadBuild() }
                        else { waitOpen = c.projectId to cid; vm.requestProjects() }   // elenco non ancora arrivato
                    } },
                    onDismiss = { vm.dismissCadBuild() },
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp))
            }
        }
        openCad?.let { (p, m) ->
            val live = projectsData?.projects?.firstOrNull { it.id == p.id }?.models?.firstOrNull { it.id == m.id } ?: m
            com.alfred.app.ui.components.ModelViewer(live, settings, onClose = { openCad = null },
                onDelete = { vm.projectDeleteModel(p, live); openCad = null }, startHolo = true, startMode = "build")
        }

        AnimatedVisibility(visible = listen == ListenState.COMMAND, enter = fadeIn(), exit = fadeOut()) {
            ListeningBanner(partial)
        }

        ChatInputBar(
            onSend = { text, image -> vm.sendChat(text, image) },
            onMic = onPushToTalk,
        )
    }
}

@Composable
private fun MessageBubble(
    msg: ChatMessage,
    showTail: Boolean,
    onAnswer: (Boolean) -> Unit = {},
    onOpenRecipe: (com.alfred.app.net.RecipeData) -> Unit = {},
    onOpenReport: (com.alfred.app.net.MonthlyReport) -> Unit = {},
    onRate: (Int) -> Unit = {},
    onOpenResearch: (com.alfred.app.net.ResearchItem) -> Unit = {},
    onOpenBusiness: (com.alfred.app.net.BusinessPlan) -> Unit = {},
    onBusinessPdf: (com.alfred.app.net.BusinessPlan) -> Unit = {},
) {
    val bg = if (msg.fromMe) OrangeLight else Color.White
    // si giudicano le risposte di testo degli esperti (non le card, le proposte o i miei messaggi)
    val rateable = msg.rateable && !msg.fromMe && !msg.agent.isNullOrBlank() && msg.suggestion == null && msg.recipe == null &&
        msg.report == null && msg.research == null && msg.business == null
    val tail = BubbleShape.TailWidth
    Row(
        Modifier
            .fillMaxWidth()
            .padding(horizontal = 6.dp, vertical = if (showTail) 3.dp else 1.dp),
        horizontalArrangement = if (msg.fromMe) Arrangement.End else Arrangement.Start,
    ) {
        Surface(
            shape = BubbleShape(msg.fromMe, showTail),
            color = bg,
            shadowElevation = 0.5.dp,
            modifier = Modifier.widthIn(max = 310.dp),
        ) {
            Column(
                Modifier.padding(
                    start = if (msg.fromMe) 10.dp else 10.dp + tail,
                    end = if (msg.fromMe) 10.dp + tail else 10.dp,
                    top = 6.dp, bottom = 5.dp,
                )
            ) {
                if (!msg.fromMe && !msg.agent.isNullOrBlank() && showTail) {
                    Text(
                        msg.agent.replaceFirstChar { it.uppercase() },
                        color = OrangeDark,
                        style = MaterialTheme.typography.labelMedium,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
                if (msg.business != null) BusinessBubble(msg.business, onOpen = { onOpenBusiness(msg.business) },
                    onPdf = { onBusinessPdf(msg.business) })
                else if (msg.research != null) ResearchBubble(msg.research) { onOpenResearch(msg.research) }
                else if (msg.report != null) ReportBubble(msg.report) { onOpenReport(msg.report) }
                else if (msg.recipe != null) RecipeBubble(msg.recipe) { onOpenRecipe(msg.recipe) }
                else {
                    msg.image?.let { bytes ->
                        val bmp = remember(msg.id) {
                            android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
                        }
                        bmp?.let {
                            androidx.compose.foundation.Image(it, contentDescription = "Foto",
                                contentScale = androidx.compose.ui.layout.ContentScale.Crop,
                                modifier = Modifier.padding(bottom = 4.dp).size(220.dp)
                                    .clip(RoundedCornerShape(10.dp)))
                        }
                    }
                    // le risposte di Alfred e degli esperti sono in markdown (tabelle, grassetto, titoli): impaginate;
                    // i miei messaggi restano testo semplice
                    if (msg.text.isNotBlank()) {
                        if (msg.fromMe) Text(msg.text, style = MaterialTheme.typography.bodyLarge)
                        else com.alfred.app.ui.components.MarkdownText(msg.text,
                            body = MaterialTheme.typography.bodyLarge, accent = Orange)
                    }
                }
                msg.link?.let { l ->
                    val ctx = androidx.compose.ui.platform.LocalContext.current
                    androidx.compose.material3.OutlinedButton(
                        onClick = {
                            runCatching {
                                ctx.startActivity(android.content.Intent(android.content.Intent.ACTION_VIEW,
                                    android.net.Uri.parse(l.url)).addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK))
                            }
                        },
                        modifier = Modifier.padding(top = 6.dp),
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                    ) { Text(l.label, color = Orange, style = MaterialTheme.typography.labelLarge) }
                }
                msg.suggestion?.let { s ->
                    Row(
                        Modifier.padding(top = 6.dp),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        androidx.compose.material3.Button(
                            onClick = { onAnswer(true) },
                            colors = androidx.compose.material3.ButtonDefaults.buttonColors(containerColor = Orange),
                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                        ) { Text(s.acceptLabel, style = MaterialTheme.typography.labelLarge) }
                        androidx.compose.material3.TextButton(
                            onClick = { onAnswer(false) },
                            contentPadding = PaddingValues(horizontal = 8.dp, vertical = 4.dp),
                        ) {
                            Text(s.declineLabel, color = if (s.decline != null) Orange else TextSecondary,
                                style = MaterialTheme.typography.labelLarge)
                        }
                    }
                }
                Row(
                    Modifier.align(Alignment.End),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (rateable) {
                        RateIcon(up = true, active = msg.rating == 1) { onRate(1) }
                        RateIcon(up = false, active = msg.rating == -1) { onRate(-1) }
                        Spacer(Modifier.width(6.dp))
                    }
                    if (msg.source == "voice") {
                        Icon(Icons.Default.Mic, null, tint = TextSecondary, modifier = Modifier.size(12.dp))
                        Spacer(Modifier.width(2.dp))
                    }
                    if (msg.ts > 0) Text(timeOf(msg.ts), style = MaterialTheme.typography.labelSmall, color = TextSecondary)
                    if (msg.fromMe) {
                        Spacer(Modifier.width(3.dp))
                        StatusIcon(msg.status)
                    }
                }
            }
        }
    }
}

@Composable
private fun ResearchBubble(r: com.alfred.app.net.ResearchItem, onOpen: () -> Unit) {
    Column(Modifier.clickable(enabled = r.status == "done", onClick = onOpen).padding(vertical = 2.dp)) {
        Text(if (r.status == "done") "🔎 ${r.title ?: r.question}" else "🔎 Ricerca non riuscita",
            style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
        Text(
            if (r.status == "done") (r.summary ?: "") else (r.error ?: r.question),
            style = MaterialTheme.typography.bodyMedium, maxLines = 4,
            overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
            modifier = Modifier.padding(top = 2.dp),
        )
        if (r.status == "done") Text(
            listOfNotNull("Leggi il rapporto (${r.sources} fonti)", r.filePath?.let { "salvato sul server" })
                .joinToString(" · "),
            style = MaterialTheme.typography.labelLarge, color = OrangeDark, modifier = Modifier.padding(top = 6.dp),
        )
    }
}

@Composable
private fun RateIcon(up: Boolean, active: Boolean, onClick: () -> Unit) {
    val icon = when {
        up && active -> Icons.Filled.ThumbUp
        up -> Icons.Outlined.ThumbUp
        active -> Icons.Filled.ThumbDown
        else -> Icons.Outlined.ThumbDown
    }
    Icon(
        icon,
        contentDescription = if (up) "Risposta utile" else "Risposta da migliorare",
        tint = if (active) (if (up) Orange else Danger) else TextSecondary.copy(alpha = 0.6f),
        modifier = Modifier
            .size(40.dp)
            .clip(androidx.compose.foundation.shape.CircleShape)
            .clickable(onClick = onClick)
            .padding(11.dp),
    )
}

/** Dopo un 👎: cosa non andava (facoltativo). Diventa il commento del giudizio. */
@Composable
private fun WhyDialog(onDismiss: () -> Unit, onSend: (String) -> Unit) {
    var text by remember { mutableStateOf("") }
    val quick = listOf("Sbagliata", "Non ha capito", "Troppo lunga", "Ha inventato")
    androidx.compose.material3.AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Cosa non andava?") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp),
                    modifier = Modifier.horizontalScroll(androidx.compose.foundation.rememberScrollState())) {
                    quick.forEach { q ->
                        androidx.compose.material3.AssistChip(onClick = { text = q }, label = { Text(q) })
                    }
                }
                androidx.compose.material3.OutlinedTextField(
                    value = text, onValueChange = { text = it.take(500) },
                    placeholder = { Text("Facoltativo: come avrebbe dovuto rispondere") },
                    modifier = Modifier.fillMaxWidth(), minLines = 2,
                )
            }
        },
        confirmButton = { androidx.compose.material3.TextButton(onClick = { onSend(text) }) { Text("Invia") } },
        dismissButton = { androidx.compose.material3.TextButton(onClick = { onSend("") }) { Text("Salta") } },
    )
}

@Composable
private fun StatusIcon(status: MsgStatus) {
    val (icon, tint) = when (status) {
        MsgStatus.PENDING -> Icons.Outlined.Schedule to TextSecondary
        MsgStatus.SENT -> Icons.Default.Done to TextSecondary
        MsgStatus.DELIVERED -> Icons.Default.DoneAll to Orange
        MsgStatus.ERROR -> Icons.Outlined.ErrorOutline to Danger
    }
    Icon(icon, contentDescription = status.name, tint = tint, modifier = Modifier.size(15.dp))
}

@Composable
private fun TypingBubble() {
    val t = rememberInfiniteTransition(label = "typing")
    Row(Modifier.padding(horizontal = 6.dp, vertical = 3.dp)) {
        Surface(shape = BubbleShape(fromMe = false), color = Color.White, shadowElevation = 0.5.dp) {
            Row(
                Modifier.padding(start = 10.dp + BubbleShape.TailWidth, end = 14.dp, top = 12.dp, bottom = 12.dp),
                horizontalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                repeat(3) { i ->
                    val a by t.animateFloat(
                        initialValue = 0.25f, targetValue = 1f,
                        animationSpec = infiniteRepeatable(tween(500, delayMillis = i * 160), RepeatMode.Reverse),
                        label = "dot$i",
                    )
                    Box(Modifier.size(8.dp).alpha(a).clip(CircleShape).background(Orange))
                }
            }
        }
    }
}

@Composable
private fun DayChip(ts: Long) {
    Box(Modifier.fillMaxWidth().padding(vertical = 8.dp), contentAlignment = Alignment.Center) {
        Surface(shape = RoundedCornerShape(8.dp), color = Color.White, shadowElevation = 0.5.dp) {
            Text(
                dayLabel(ts),
                modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                style = MaterialTheme.typography.labelMedium,
                color = TextSecondary,
            )
        }
    }
}

@Composable
private fun ListeningBanner(partial: String) {
    Surface(color = Color.White, shadowElevation = 2.dp, modifier = Modifier.fillMaxWidth()) {
        Row(Modifier.padding(horizontal = 16.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            val t = rememberInfiniteTransition(label = "mic")
            val a by t.animateFloat(1f, 0.3f, infiniteRepeatable(tween(500), RepeatMode.Reverse), label = "a")
            Icon(Icons.Default.Mic, null, tint = Orange, modifier = Modifier.alpha(a))
            Spacer(Modifier.width(10.dp))
            Text(
                partial.ifBlank { "Ti ascolto…" },
                style = MaterialTheme.typography.bodyMedium,
                fontStyle = FontStyle.Italic,
                color = if (partial.isBlank()) TextSecondary else MaterialTheme.colorScheme.onSurface,
            )
        }
    }
}

@Composable
private fun ChatInputBar(onSend: (String, ByteArray?) -> Unit, onMic: () -> Unit) {
    var text by rememberSaveable { mutableStateOf("") }
    // foto da allegare («cos'è questo?»): fotocamera o galleria, ridotta a ~1024 px e JPEG < 400 KB
    val context = androidx.compose.ui.platform.LocalContext.current
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    var photo by remember { mutableStateOf<ByteArray?>(null) }
    var menu by remember { mutableStateOf(false) }
    val shot = remember { java.io.File(context.cacheDir, "foto").apply { mkdirs() }.let { java.io.File(it, "chat.jpg") } }
    fun load(uri: android.net.Uri) = scope.launch {
        photo = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            com.alfred.app.ui.food.FoodImages.fromUri(context, uri)?.let { com.alfred.app.ui.food.FoodImages.jpeg(it) }
        }
    }
    val camera = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.TakePicture()) { ok ->
        if (ok) load(android.net.Uri.fromFile(shot))
    }
    val gallery = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.PickVisualMedia()) { uri -> if (uri != null) load(uri) }
    photo?.let { bytes ->
        val bmp = remember(bytes) { android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap() }
        Row(Modifier.padding(start = 12.dp, top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            bmp?.let {
                androidx.compose.foundation.Image(it, "Foto da mandare", contentScale = androidx.compose.ui.layout.ContentScale.Crop,
                    modifier = Modifier.size(64.dp).clip(RoundedCornerShape(8.dp)))
            }
            Spacer(Modifier.width(8.dp))
            Text("Scrivi o di' la domanda (es. «cos'è?»), poi invia", style = MaterialTheme.typography.bodySmall,
                color = TextSecondary, modifier = Modifier.weight(1f))
            androidx.compose.material3.TextButton(onClick = { photo = null }) { Text("Togli", color = TextSecondary) }
        }
    }
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 6.dp, vertical = 6.dp),
        verticalAlignment = Alignment.Bottom,
    ) {
        Box {
            IconButton(onClick = { menu = true }, modifier = Modifier.size(52.dp)) {
                Icon(Icons.Outlined.PhotoCamera, contentDescription = "Manda una foto", tint = TextSecondary)
            }
            androidx.compose.material3.DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                androidx.compose.material3.DropdownMenuItem(text = { Text("Scatta una foto") }, onClick = {
                    menu = false
                    camera.launch(androidx.core.content.FileProvider.getUriForFile(context, "${context.packageName}.files", shot))
                })
                androidx.compose.material3.DropdownMenuItem(text = { Text("Dalla galleria") }, onClick = {
                    menu = false
                    gallery.launch(androidx.activity.result.PickVisualMediaRequest(
                        androidx.activity.result.contract.ActivityResultContracts.PickVisualMedia.ImageOnly))
                })
            }
        }
        Surface(
            shape = RoundedCornerShape(24.dp),
            color = Color.White,
            shadowElevation = 1.dp,
            modifier = Modifier.weight(1f),
        ) {
            TextField(
                value = text,
                onValueChange = { text = it },
                placeholder = { Text("Messaggio", color = TextSecondary) },
                maxLines = 5,
                colors = TextFieldDefaults.colors(
                    focusedContainerColor = Color.Transparent,
                    unfocusedContainerColor = Color.Transparent,
                    focusedIndicatorColor = Color.Transparent,
                    unfocusedIndicatorColor = Color.Transparent,
                    cursorColor = Orange,
                ),
                modifier = Modifier.fillMaxWidth(),
            )
        }
        Spacer(Modifier.width(6.dp))
        val empty = text.isBlank() && photo == null
        IconButton(
            onClick = {
                if (empty) onMic() else { onSend(text, photo); text = ""; photo = null }
            },
            colors = IconButtonDefaults.iconButtonColors(containerColor = Orange, contentColor = Color.White),
            modifier = Modifier.size(52.dp),
        ) {
            Icon(
                if (empty) Icons.Default.Mic else Icons.AutoMirrored.Filled.Send,
                contentDescription = if (empty) "Parla ad Alfred" else "Invia",
            )
        }
    }
}

// ---------- utility date ----------

private fun timeOf(ts: Long): String = SimpleDateFormat("HH:mm", Locale.ITALY).format(Date(ts))

private fun sameDay(a: Long, b: Long): Boolean {
    val ca = Calendar.getInstance().apply { timeInMillis = a }
    val cb = Calendar.getInstance().apply { timeInMillis = b }
    return ca.get(Calendar.YEAR) == cb.get(Calendar.YEAR) && ca.get(Calendar.DAY_OF_YEAR) == cb.get(Calendar.DAY_OF_YEAR)
}

private fun dayLabel(ts: Long): String {
    val now = System.currentTimeMillis()
    return when {
        sameDay(ts, now) -> "Oggi"
        sameDay(ts, now - 86_400_000L) -> "Ieri"
        else -> SimpleDateFormat("d MMMM yyyy", Locale.ITALY).format(Date(ts))
    }
}


/** Ricetta del cuoco in chat: anteprima compatta, la ricetta intera si apre nel foglio (con ⭐ Salva). */
@Composable
private fun RecipeBubble(r: com.alfred.app.net.RecipeData, onOpen: () -> Unit) {
    Column(Modifier.clickable(onClick = onOpen)) {
        Text("🍳 ${r.title}", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
        Text(
            listOfNotNull(r.minutes?.let { "$it min" }, r.kcal?.let { "~$it kcal" }, "${r.ingredients.size} ingredienti")
                .joinToString("  ·  "),
            style = MaterialTheme.typography.bodySmall, color = TextSecondary,
        )
        Text("Apri la ricetta →", color = Orange, fontWeight = FontWeight.SemiBold,
            style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 6.dp))
    }
}


/** In cima alla chat: carica i messaggi dei giorni precedenti (all'apertura si vedono solo quelli di oggi). */
@Composable
private fun OlderButton(onClick: () -> Unit) {
    Box(Modifier.fillMaxWidth().padding(vertical = 6.dp), contentAlignment = Alignment.Center) {
        androidx.compose.material3.TextButton(onClick = onClick) {
            Text("Mostra messaggi precedenti", color = Orange, fontWeight = FontWeight.SemiBold)
        }
    }
}


/** Resoconto mensile in chat: titolo e agent che l'hanno scritto; il testo intero si apre nel foglio. */
@Composable
private fun ReportBubble(r: com.alfred.app.net.MonthlyReport, onOpen: () -> Unit) {
    Column(Modifier.clickable(onClick = onOpen)) {
        Text("📊 ${r.title}", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
        Text(r.sections.joinToString("  ·  ") { "${it.emoji} ${it.label}" },
            style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        Text("Apri il resoconto →", color = Orange, fontWeight = FontWeight.SemiBold,
            style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 6.dp))
    }
}

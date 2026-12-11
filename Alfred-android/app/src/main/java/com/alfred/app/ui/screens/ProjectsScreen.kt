package com.alfred.app.ui.screens

import androidx.compose.foundation.background
import com.alfred.app.ui.components.DrawingViewer
import com.alfred.app.ui.components.ModelThumbnail
import com.alfred.app.ui.components.ModelViewer
import com.alfred.app.net.ProjectModel
import com.alfred.app.data.AppSettings
import com.alfred.app.ui.components.DrawingThumbnail
import com.alfred.app.net.ProjectDrawing
import androidx.compose.material.icons.outlined.Draw
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.border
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
import androidx.compose.material.icons.automirrored.outlined.OpenInNew
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.Build
import androidx.compose.material.icons.outlined.ViewInAr
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Code
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.ExpandLess
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material.icons.outlined.Link
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.RadioButtonUnchecked
import androidx.compose.material.icons.outlined.Schema
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.HorizontalDivider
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
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.net.Project
import com.alfred.app.net.ProjectNote
import com.alfred.app.net.ProjectPart
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Online
import com.alfred.app.ui.theme.Orange
import kotlinx.coroutines.launch
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import java.util.Locale

/**
 * Officina: i progetti che costruisci con Alfred (es. il bracciale con sensori).
 * Si creano e si fanno avanzare parlando con l'Officina; qui si spuntano i passi, si segna cosa è stato
 * comprato e si leggono e copiano codice e schemi salvati.
 */
@Composable
fun ProjectsScreen(vm: MainViewModel, padding: PaddingValues, onAskAlfred: (String) -> Unit) {
    val data by vm.projects.collectAsStateWithLifecycle()
    var openNote by remember { mutableStateOf<Pair<Project, ProjectNote>?>(null) }
    var openDrawing by remember { mutableStateOf<Pair<Project, ProjectDrawing>?>(null) }
    var openModel by remember { mutableStateOf<Pair<Project, ProjectModel>?>(null) }
    val settings by vm.settings.collectAsStateWithLifecycle()
    var confirmDelete by remember { mutableStateOf<Project?>(null) }

    LaunchedEffect(Unit) { vm.requestProjects() }

    Box(Modifier.fillMaxSize().padding(padding)) {
        val d = data
        when {
            d == null -> CircularProgressIndicator(Modifier.align(Alignment.Center), color = Orange)
            d.projects.isEmpty() -> EmptyProjects(onAskAlfred)
            else -> LazyColumn(
                Modifier.fillMaxSize(),
                contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 96.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                items(d.projects, key = { it.id }) { p ->
                    ProjectCard(
                        p,
                        startExpanded = d.projects.size == 1,
                        onStep = { s -> vm.projectStep(p, s) },
                        onPart = { part, status -> vm.projectPart(p, part, status) },
                        onNote = { n -> openNote = p to n },
                        onDrawing = { dr -> openDrawing = p to dr },
                        settings = settings,
                        onModel = { m -> openModel = p to m },
                        onAsk = onAskAlfred,
                        onStatus = { st -> vm.projectStatus(p, st) },
                        onDelete = { confirmDelete = p },
                        vm = vm,
                    )
                }
            }
        }
        if (data != null) ExtendedFloatingActionButton(
            onClick = { onAskAlfred("Voglio iniziare un nuovo progetto") },
            containerColor = Orange, contentColor = Color.White,
            icon = { Icon(Icons.Outlined.Add, null) }, text = { Text("Nuovo progetto") },
            modifier = Modifier.align(Alignment.BottomEnd).padding(16.dp),
        )
    }

    openDrawing?.let { (p, dr) ->
        // il disegno aperto si aggiorna se l'Officina ne salva una nuova versione
        val live = data?.projects?.firstOrNull { it.id == p.id }?.drawings?.firstOrNull { it.id == dr.id }
        if (live != null) DrawingViewer(live, onClose = { openDrawing = null },
            onDelete = { vm.projectDeleteDrawing(p, live); openDrawing = null })
    }
    openModel?.let { (p, m) ->
        // anche il modello aperto si aggiorna quando l'Officina ne salva una nuova versione
        val live = data?.projects?.firstOrNull { it.id == p.id }?.models?.firstOrNull { it.id == m.id }
        if (live != null) ModelViewer(live, settings, onClose = { openModel = null },
            onDelete = { vm.projectDeleteModel(p, live); openModel = null })
    }
    openNote?.let { (p, n) ->
        NoteDialog(n, onClose = { openNote = null }, onDelete = { vm.projectDeleteNote(p, n); openNote = null })
    }
    confirmDelete?.let { p ->
        AlertDialog(
            onDismissRequest = { confirmDelete = null },
            title = { Text("Eliminare «${p.title}»?") },
            text = { Text("Si cancellano componenti, passi, codice e schemi salvati. Se vuoi solo fermarlo, mettilo in pausa.") },
            confirmButton = {
                TextButton(onClick = { vm.projectDelete(p); confirmDelete = null }) { Text("Elimina", color = Danger) }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = null }) { Text("Annulla") } },
        )
    }
}

@Composable
private fun EmptyProjects(onAsk: (String) -> Unit) {
    Column(
        Modifier.fillMaxSize().padding(32.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Icon(Icons.Outlined.Build, null, tint = Orange, modifier = Modifier.size(56.dp))
        Spacer(Modifier.size(12.dp))
        Text("L'Officina è vuota", style = MaterialTheme.typography.titleMedium)
        Text(
            "Racconta ad Alfred cosa vuoi costruire: sceglie i componenti con i datasheet, scrive il codice " +
                "e ti guida passo passo.",
            color = TextSecondary, style = MaterialTheme.typography.bodyMedium,
            modifier = Modifier.padding(top = 6.dp, bottom = 16.dp),
        )
        OutlinedButton(onClick = { onAsk("Voglio costruire un bracciale con sensori da collegare a Health Connect") }) {
            Text("Es. un bracciale con sensori")
        }
    }
}

private val DRAWING_KIND = mapOf("collegamenti" to "Collegamenti", "blocchi" to "Schema a blocchi",
    "vista" to "Vista quotata", "prodotto" to "Design del prodotto")

private fun euro(v: Double?) = if (v == null) "prezzo ?" else String.format(Locale.ITALY, "%.2f €", v)

private val STATUS_LABEL = mapOf("active" to "In corso", "paused" to "In pausa", "done" to "Finito")
private val PART_NEXT = mapOf("da comprare" to "ordinato", "ordinato" to "preso", "preso" to "da comprare")

@Composable
private fun ProjectCard(
    p: Project,
    startExpanded: Boolean,
    onStep: (com.alfred.app.net.ProjectStep) -> Unit,
    onPart: (ProjectPart, String) -> Unit,
    onNote: (ProjectNote) -> Unit,
    onDrawing: (ProjectDrawing) -> Unit,
    settings: AppSettings?,
    onModel: (ProjectModel) -> Unit,
    onAsk: (String) -> Unit,
    onStatus: (String) -> Unit,
    onDelete: () -> Unit,
    vm: MainViewModel? = null,
) {
    var expanded by rememberSaveable(p.id) { mutableStateOf(startExpanded) }
    var menu by remember { mutableStateOf(false) }
    val uri = LocalUriHandler.current
    val done = p.steps.count { it.done }
    val muted = p.status != "active"

    Card(
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        elevation = CardDefaults.cardElevation(1.dp),
    ) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f).clickable { expanded = !expanded }) {
                    Text(p.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                        color = if (muted) TextSecondary else MaterialTheme.colorScheme.onSurface)
                    Text(
                        "${STATUS_LABEL[p.status] ?: p.status} · passi $done/${p.steps.size}" +
                            (if (p.parts.isNotEmpty()) " · ${euro(p.cost)}" else ""),
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                    )
                }
                IconButton(onClick = { expanded = !expanded }) {
                    Icon(if (expanded) Icons.Outlined.ExpandLess else Icons.Outlined.ExpandMore, "Dettagli")
                }
                Box {
                    IconButton(onClick = { menu = true }) { Icon(Icons.Outlined.MoreVert, "Altro") }
                    DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                        if (p.status == "active") DropdownMenuItem(text = { Text("Metti in pausa") },
                            onClick = { menu = false; onStatus("paused") })
                        else DropdownMenuItem(text = { Text("Riprendi") }, onClick = { menu = false; onStatus("active") })
                        if (p.status != "done") DropdownMenuItem(text = { Text("Segna come finito") },
                            onClick = { menu = false; onStatus("done") })
                        DropdownMenuItem(text = { Text("Elimina", color = Danger) },
                            leadingIcon = { Icon(Icons.Outlined.DeleteOutline, null, tint = Danger) },
                            onClick = { menu = false; onDelete() })
                    }
                }
            }
            if (p.steps.isNotEmpty()) LinearProgressIndicator(
                progress = { done.toFloat() / p.steps.size },
                color = if (done == p.steps.size) Online else Orange, trackColor = OrangeSoft,
                modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
            )
            p.nextStep?.takeIf { !expanded && p.status == "active" }?.let {
                Text("Prossimo: $it", style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 8.dp))
            }

            if (expanded) {
                p.goal?.let {
                    Text(it, style = MaterialTheme.typography.bodyMedium, color = TextSecondary,
                        modifier = Modifier.padding(top = 10.dp))
                }
                if (p.steps.isNotEmpty()) {
                    SectionTitle("Passi")
                    p.steps.forEach { s ->
                        Row(
                            Modifier.fillMaxWidth().clickable { onStep(s) }.padding(vertical = 6.dp),
                            verticalAlignment = Alignment.Top,
                        ) {
                            Icon(
                                if (s.done) Icons.Outlined.CheckCircle else Icons.Outlined.RadioButtonUnchecked,
                                if (s.done) "Fatto" else "Da fare",
                                tint = if (s.done) Online else TextSecondary, modifier = Modifier.size(22.dp),
                            )
                            Column(Modifier.padding(start = 10.dp)) {
                                Text("${s.idx}. ${s.title}", style = MaterialTheme.typography.bodyMedium,
                                    textDecoration = if (s.done) TextDecoration.LineThrough else null,
                                    color = if (s.done) TextSecondary else MaterialTheme.colorScheme.onSurface)
                                s.detail?.takeIf { !s.done }?.let {
                                    Text(it, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                                }
                            }
                        }
                    }
                }
                if (p.parts.isNotEmpty()) {
                    SectionTitle("Componenti · da comprare ${euro(p.toBuy)}")
                    p.parts.forEach { part ->
                        Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text("${part.qty}× ${part.name}", style = MaterialTheme.typography.bodyMedium)
                                Text(listOfNotNull(euro(part.price), part.notes).joinToString(" · "),
                                    style = MaterialTheme.typography.bodySmall, color = TextSecondary, maxLines = 2)
                            }
                            part.url?.let { u ->
                                IconButton(onClick = { runCatching { uri.openUri(u) } }) {
                                    Icon(Icons.Outlined.Link, "Apri il link", tint = Orange)
                                }
                            }
                            PartStatusChip(part.status) { onPart(part, PART_NEXT[part.status] ?: "da comprare") }
                        }
                    }
                }
                if (p.models.isNotEmpty()) {
                    SectionTitle("Modelli 3D")
                    Row(
                        Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(vertical = 4.dp),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        p.models.forEach { m ->
                            Column(Modifier.width(220.dp).clickable { onModel(m) }) {
                                ModelThumbnail(m, settings, Modifier.fillMaxWidth().height(150.dp)
                                    .clip(RoundedCornerShape(10.dp))
                                    .border(1.dp, MaterialTheme.colorScheme.outlineVariant, RoundedCornerShape(10.dp)))
                                Text(m.title, style = MaterialTheme.typography.bodyMedium, maxLines = 1,
                                    modifier = Modifier.padding(top = 4.dp))
                                Text("3D · v${m.version} · ${m.material.uppercase()}" +
                                    (m.mass?.let { " · ${"%.0f".format(it)} g" } ?: ""),
                                    style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                            }
                        }
                    }
                }
                if (p.pcbs.isNotEmpty()) {
                    SectionTitle("Circuito stampato")
                    vm?.let { v -> p.pcbs.forEach { b -> PcbCard(v, p, b, settings) } }
                } else if (p.drawings.any { it.kind == "collegamenti" }) {
                    TextButton(onClick = {
                        onAsk("Officina: fammi il circuito stampato (KiCad) del progetto «${p.title}» dallo schema " +
                            "dei collegamenti, con il pinout fisico dei moduli")
                    }) { Text("Crea il circuito stampato (KiCad)", color = Orange) }
                }
                if (p.models.isEmpty() && p.drawings.isNotEmpty()) {
                    // progetti nati prima del laboratorio 3D: solo disegni. L'Officina costruisce il modello CAD
                    // partendo da disegni e misure, e da lì c'è l'ologramma (costruzione, esploso, pezzi)
                    androidx.compose.material3.OutlinedButton(
                        onClick = {
                            onAsk("Officina: crea il modello 3D del progetto «${p.title}» dai suoi disegni (cad_from_drawing), " +
                                "con le stesse misure, così lo vedo in ologramma")
                        },
                        modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
                        shape = RoundedCornerShape(12.dp),
                    ) {
                        Icon(Icons.Outlined.ViewInAr, null, modifier = Modifier.size(18.dp), tint = Orange)
                        Spacer(Modifier.width(6.dp))
                        Text("Crea il modello 3D e l'ologramma", color = Orange)
                    }
                    Text("Per ora ha solo i disegni: puoi già vederli in ologramma aprendoli (icona del cubo).",
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                }
                SectionTitle("Disegni")
                if (p.drawings.isEmpty()) {
                    TextButton(onClick = {
                        onAsk("Fai i disegni del progetto «${p.title}»: schema a blocchi, collegamenti, " +
                            "vista quotata e, se è un prodotto, il suo design")
                    }) {
                        Icon(Icons.Outlined.Draw, null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Chiedi all'Officina di disegnarlo")
                    }
                } else Row(
                    Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(vertical = 4.dp),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    // il design del prodotto per primo: è la "copertina" del progetto
                    p.drawings.sortedBy { if (it.kind == "prodotto") 0 else 1 }.forEach { dr ->
                        Column(Modifier.width(190.dp).clickable { onDrawing(dr) }) {
                            DrawingThumbnail(dr, Modifier.fillMaxWidth().height(130.dp)
                                .clip(RoundedCornerShape(10.dp))
                                .border(1.dp, MaterialTheme.colorScheme.outlineVariant, RoundedCornerShape(10.dp)))
                            Text(dr.title, style = MaterialTheme.typography.bodyMedium, maxLines = 1,
                                modifier = Modifier.padding(top = 4.dp))
                            Text(DRAWING_KIND[dr.kind] ?: dr.kind, style = MaterialTheme.typography.bodySmall,
                                color = TextSecondary)
                        }
                    }
                }
                if (p.notes.isNotEmpty()) {
                    SectionTitle("Codice, schemi e note")
                    p.notes.forEach { n ->
                        Row(
                            Modifier.fillMaxWidth().clickable { onNote(n) }.padding(vertical = 8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(noteIcon(n.kind), null, tint = Orange, modifier = Modifier.size(20.dp))
                            Column(Modifier.padding(start = 10.dp).weight(1f)) {
                                Text(n.title, style = MaterialTheme.typography.bodyMedium)
                                Text(listOfNotNull(n.filename ?: n.kind, n.lang, "${n.body.lines().size} righe")
                                    .joinToString(" · "),
                                    style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                            }
                            Icon(Icons.AutoMirrored.Outlined.OpenInNew, null, tint = TextSecondary, modifier = Modifier.size(18.dp))
                        }
                    }
                }
                p.folder?.let { folder ->
                    val clipboard = LocalClipboardManager.current
                    Row(
                        Modifier.fillMaxWidth().padding(top = 10.dp)
                            .clickable { clipboard.setText(AnnotatedString("progetti/$folder/")) },
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(Icons.Outlined.Description, null, tint = TextSecondary, modifier = Modifier.size(16.dp))
                        Text("Sul server: progetti/$folder/", style = MaterialTheme.typography.bodySmall,
                            color = TextSecondary, fontFamily = FontFamily.Monospace,
                            modifier = Modifier.padding(start = 6.dp).weight(1f))
                        Icon(Icons.Outlined.ContentCopy, "Copia il percorso", tint = TextSecondary,
                            modifier = Modifier.size(16.dp))
                    }
                }
                HorizontalDivider(Modifier.padding(top = 10.dp))
                TextButton(onClick = {
                    onAsk(if (p.nextStep != null) "Lavoriamo al progetto «${p.title}»: aiutami con il prossimo passo"
                          else "Progetto «${p.title}»: cosa manca per finirlo?")
                }) {
                    Icon(Icons.AutoMirrored.Outlined.Chat, null, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("Chiedi all'Officina")
                }
            }
        }
    }
}

@Composable
private fun SectionTitle(text: String) {
    Text(text, style = MaterialTheme.typography.labelLarge, color = Orange, fontWeight = FontWeight.SemiBold,
        modifier = Modifier.padding(top = 14.dp, bottom = 4.dp))
}

@Composable
private fun PartStatusChip(status: String, onClick: () -> Unit) {
    val (bg, fg) = when (status) {
        "preso" -> Online.copy(alpha = 0.15f) to Online
        "ordinato" -> OrangeSoft to Orange
        else -> MaterialTheme.colorScheme.surfaceVariant to TextSecondary
    }
    Text(
        status, style = MaterialTheme.typography.labelMedium, color = fg,
        modifier = Modifier.background(bg, RoundedCornerShape(50)).clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 4.dp),
    )
}

private fun noteIcon(kind: String): ImageVector = when (kind) {
    "codice" -> Icons.Outlined.Code
    "schema" -> Icons.Outlined.Schema
    "fonte" -> Icons.Outlined.Link
    else -> Icons.Outlined.Description
}

@Composable
private fun NoteDialog(n: ProjectNote, onClose: () -> Unit, onDelete: () -> Unit) {
    val clipboard = LocalClipboardManager.current
    var copied by remember { mutableStateOf(false) }
    var askDelete by remember { mutableStateOf(false) }
    val mono = n.kind == "codice" || n.kind == "schema"
    val vScroll = rememberScrollState()
    val hScroll = rememberScrollState()
    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Card(Modifier.fillMaxWidth().padding(12.dp).heightIn(max = 640.dp), shape = RoundedCornerShape(16.dp)) {
            Column(Modifier.padding(16.dp)) {
                Text(n.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                Text(listOfNotNull(n.filename, n.kind, n.lang).joinToString(" · "), style = MaterialTheme.typography.bodySmall,
                    color = TextSecondary)
                Box(
                    Modifier.weight(1f, fill = false).padding(top = 10.dp)
                        .background(MaterialTheme.colorScheme.surfaceVariant, RoundedCornerShape(10.dp))
                        .verticalScroll(vScroll)
                        .then(if (mono) Modifier.horizontalScroll(hScroll) else Modifier)
                        .padding(12.dp),
                ) {
                    Text(n.body, fontFamily = if (mono) FontFamily.Monospace else FontFamily.Default,
                        fontSize = if (mono) 12.sp else 14.sp, softWrap = !mono)
                }
                Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = { askDelete = true }) { Text("Elimina", color = Danger) }
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = { clipboard.setText(AnnotatedString(n.body)); copied = true }) {
                        Icon(Icons.Outlined.ContentCopy, null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(6.dp))
                        Text(if (copied) "Copiato" else "Copia")
                    }
                    TextButton(onClick = onClose) { Text("Chiudi") }
                }
            }
        }
    }
    if (askDelete) AlertDialog(
        onDismissRequest = { askDelete = false },
        title = { Text("Eliminare «${n.title}»?") },
        confirmButton = { TextButton(onClick = { askDelete = false; onDelete() }) { Text("Elimina", color = Danger) } },
        dismissButton = { TextButton(onClick = { askDelete = false }) { Text("Annulla") } },
    )
}

/** Un circuito stampato: misure, componenti, avvisi da verificare; il progetto KiCad si condivide come zip. */
@Composable
private fun PcbCard(vm: MainViewModel, p: com.alfred.app.net.Project, b: com.alfred.app.net.ProjectPcb,
                    settings: com.alfred.app.data.AppSettings?) {
    val context = androidx.compose.ui.platform.LocalContext.current
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    var confirm by remember { mutableStateOf(false) }
    androidx.compose.material3.Surface(color = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = .5f),
        shape = RoundedCornerShape(12.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
        Column(Modifier.padding(12.dp)) {
            Text(b.title.ifEmpty { b.name }, style = MaterialTheme.typography.bodyMedium, maxLines = 2)
            Text("KiCad · v${b.version}" + (b.size?.takeIf { it.size == 2 }?.let { s ->
                " · ${"%.0f".format(s[0])} × ${"%.0f".format(s[1])} mm" } ?: "") +
                " · ${b.parts} componenti · ${b.nets} reti",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            b.warnings.take(3).forEach {
                Text("⚠ $it", style = MaterialTheme.typography.bodySmall, color = Orange, maxLines = 3)
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                TextButton(enabled = settings != null && !busy, onClick = {
                    val s = settings ?: return@TextButton
                    scope.launch {
                        busy = true
                        com.alfred.app.ui.components.ModelFiles.downloadPcb(context, s, b)?.let {
                            com.alfred.app.ui.components.shareFile(context, it, "${b.name}-kicad.zip",
                                "application/zip", "${p.title} — circuito stampato (KiCad)")
                        }
                        busy = false
                    }
                }) { Text(if (busy) "Preparo…" else "Condividi il progetto KiCad", color = Orange) }
                Spacer(Modifier.weight(1f))
                IconButton(onClick = { confirm = true }) {
                    Icon(Icons.Outlined.DeleteOutline, "Elimina il circuito stampato", tint = TextSecondary)
                }
            }
        }
    }
    if (confirm) androidx.compose.material3.AlertDialog(
        onDismissRequest = { confirm = false },
        title = { Text("Eliminare il circuito stampato?") },
        text = { Text("Il progetto KiCad «${b.name}» sparisce dal server.") },
        confirmButton = { TextButton(onClick = { confirm = false; vm.projectDeletePcb(p, b) }) { Text("Elimina") } },
        dismissButton = { TextButton(onClick = { confirm = false }) { Text("Annulla") } },
    )
}

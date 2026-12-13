package com.alfred.app.ui.body

import android.graphics.Bitmap
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.ChangeHistory
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.PhotoCamera
import androidx.compose.material.icons.outlined.PhotoLibrary
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.FileProvider
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import coil.compose.AsyncImage
import coil.request.ImageRequest
import com.alfred.app.data.AlfredRepository.BodyScanState
import com.alfred.app.data.AppSettings
import com.alfred.app.net.BodyScan
import com.alfred.app.net.BodyScanRun
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.components.HoloCyan
import com.alfred.app.ui.components.HoloDark
import com.alfred.app.ui.components.Model3DView
import com.alfred.app.ui.components.ModelFiles
import com.alfred.app.ui.components.PyramidDialog
import com.alfred.app.ui.food.FoodImages
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Online
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Scansione del corpo per il Personal Trainer: due foto (fronte e lato) e poche misure col metro da sarta.
 * Il server calcola grasso %, massa magra, fabbisogno e obiettivo con limiti di sicurezza, e prepara due avatar 3D
 * (oggi e obiettivo) da guardare in stile ologramma, anche con la piramide sullo schermo. Le foto restano solo sul
 * server dell'utente, senza metadati, e si cancellano da qui.
 */
@Composable
fun BodyScanScreen(vm: MainViewModel, onDismiss: () -> Unit) {
    val state by vm.bodyScan.collectAsStateWithLifecycle()
    val scans by vm.bodyScans.collectAsStateWithLifecycle()
    val settings by vm.settings.collectAsStateWithLifecycle()
    var open by remember { mutableStateOf<BodyScan?>(null) }
    var newScan by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { vm.requestBodyScans(); vm.requestBody() }
    LaunchedEffect(state) { (state as? BodyScanState.Done)?.let { open = it.result.scan; newScan = false } }

    Dialog(onDismissRequest = { vm.resetBodyScan(); onDismiss() },
        properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(color = Color.White, modifier = Modifier.fillMaxSize()) {
            Column(Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding()) {
                Row(Modifier.fillMaxWidth().padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
                    val inner = open != null || newScan
                    IconButton(onClick = {
                        if (inner) { open = null; newScan = false; vm.resetBodyScan() } else onDismiss()
                    }) { Icon(if (inner) Icons.Outlined.ArrowBack else Icons.Outlined.Close, "Indietro") }
                    Text(when {
                        open != null -> "Scansione del " + day(open!!.created)
                        newScan -> "Nuova scansione"
                        else -> "Il mio corpo in 3D"
                    }, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                }
                val s = open
                when {
                    s != null -> ScanResult(vm, s, settings,
                        text = (state as? BodyScanState.Done)?.result?.takeIf { it.scan.id == s.id }?.text,
                        onDelete = { vm.deleteBodyScan(s.id); open = null; vm.resetBodyScan() })
                    newScan -> ScanForm(vm, state)
                    else -> ScanHome(vm, scans, onNew = { vm.resetBodyScan(); newScan = true }, onOpen = { open = it })
                }
            }
        }
    }
}

// ---------------------------------------------------------------- elenco

@Composable
private fun ScanHome(vm: MainViewModel, scans: List<BodyScan>, onNew: () -> Unit, onOpen: (BodyScan) -> Unit) {
    val context = LocalContext.current
    var confirmAll by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("Due foto e qualche misura: ti dico quanto grasso perdere, quanta massa puoi mettere e in quanto tempo, " +
            "e vedi il tuo corpo di oggi e quello dell'obiettivo in 3D.",
            style = MaterialTheme.typography.bodyMedium, color = TextSecondary)
        Button(onClick = onNew, colors = ButtonDefaults.buttonColors(containerColor = Orange),
            shape = RoundedCornerShape(14.dp), modifier = Modifier.fillMaxWidth().height(50.dp)) {
            Text("Nuova scansione", fontWeight = FontWeight.SemiBold)
        }
        if (scans.isNotEmpty()) {
            Text("Storico", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            scans.forEachIndexed { i, s ->
                val prev = scans.getOrNull(i + 1)
                Surface(color = OrangeSoft, shape = RoundedCornerShape(14.dp),
                    modifier = Modifier.fillMaxWidth().clickable { onOpen(s) }) {
                    Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(day(s.created), fontWeight = FontWeight.SemiBold)
                            Text(listOfNotNull(
                                s.bodyFat?.let { "grasso ${f1(it)}%" },
                                s.leanKg?.let { "magra ${f1(it)} kg" },
                                s.plan?.obiettivo,
                            ).joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                        }
                        if (prev?.bodyFat != null && s.bodyFat != null) {
                            val d = s.bodyFat - prev.bodyFat
                            Text((if (d > 0) "+" else "") + f1(d) + " pt",
                                color = if (d <= 0) Online else Danger, fontWeight = FontWeight.SemiBold)
                        }
                    }
                }
            }
            TextButton(onClick = { confirmAll = true }) { Text("Cancella tutte le scansioni e le foto", color = Danger) }
        }
        Text("Le foto restano solo sul tuo server, senza posizione né dati del telefono; le vede soltanto il modello " +
            "di visione che stima lo sviluppo muscolare. I numeri sono stime da allenatore, non una diagnosi.",
            style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        Spacer(Modifier.height(12.dp))
    }
    if (confirmAll) AlertDialog(
        onDismissRequest = { confirmAll = false },
        title = { Text("Cancellare tutte le scansioni?") },
        text = { Text("Foto, avatar e numeri spariscono dal server. Non si può annullare.") },
        confirmButton = { TextButton(onClick = {
            confirmAll = false; vm.deleteBodyScan(null); ModelFiles.forgetBody(context, null)
        }) { Text("Cancella", color = Danger) } },
        dismissButton = { TextButton(onClick = { confirmAll = false }) { Text("Annulla") } },
    )
}

// ---------------------------------------------------------------- modulo

@Composable
private fun ScanForm(vm: MainViewModel, state: BodyScanState) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val body by vm.body.collectAsStateWithLifecycle()
    val b = body
    var sex by remember(b?.sex) { mutableStateOf(b?.sex?.lowercase()?.take(1) ?: "") }
    var age by remember(b?.age) { mutableStateOf(b?.age?.toString().orEmpty()) }
    var height by remember(b?.heightCm) { mutableStateOf(b?.heightCm?.toString().orEmpty()) }
    var weight by remember(b?.weightKg) { mutableStateOf(b?.weightKg?.let(::f1).orEmpty()) }
    var waist by remember { mutableStateOf("") }
    var neck by remember { mutableStateOf("") }
    var hip by remember { mutableStateOf("") }
    var bia by remember { mutableStateOf("") }
    var years by remember { mutableStateOf("") }
    var activity by remember(b?.activityLevel) { mutableStateOf(b?.activityLevel ?: "moderato") }
    var goal by remember(b?.goal) { mutableStateOf(when (b?.goal) {
        "dimagrimento" -> "dimagrire"; "ipertrofia" -> "massa"; "mantenimento" -> "mantenimento"
        else -> "ricomposizione" }) }
    var front by remember { mutableStateOf<Bitmap?>(null) }
    var side by remember { mutableStateOf<Bitmap?>(null) }
    var consent by remember { mutableStateOf(false) }
    var frames3d by remember { mutableStateOf<List<String>?>(null) }
    var capturing3d by remember { mutableStateOf(false) }

    // foto: fotocamera (file nella cache, condiviso con FileProvider) o galleria
    var target by remember { mutableStateOf("front") }
    val shot = remember { File(context.cacheDir, "foto").apply { mkdirs() }.let { File(it, "scatto.jpg") } }
    fun setPhoto(uri: Uri) = scope.launch {
        val bmp = withContext(Dispatchers.IO) {
            FoodImages.fromUri(context, uri)?.let { FoodImages.scaled(it, maxSide = 1280) }
        } ?: return@launch
        if (target == "front") front = bmp else side = bmp
    }
    val camera = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
        if (ok) setPhoto(Uri.fromFile(shot))
    }
    val gallery = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) setPhoto(uri)
    }
    fun takePhoto(which: String) {
        target = which
        camera.launch(FileProvider.getUriForFile(context, "${context.packageName}.files", shot))
    }
    fun pick(which: String) {
        target = which
        gallery.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
    }

    val running = state == BodyScanState.Running
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)) {
        // scansione 3D: l'ologramma diventa il tuo corpo vero (forma e colori), non un manichino
        Surface(color = HoloDark, shape = RoundedCornerShape(14.dp), modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("Scansione 3D di te", color = HoloCyan, fontWeight = FontWeight.SemiBold)
                Text(frames3d?.let { "Ripresa pronta: ${it.size} fotogrammi. L'ologramma sarà il tuo corpo." }
                    ?: "Telefono fermo, giri su te stesso per 20 secondi: l'ologramma avrà la tua forma e i tuoi " +
                    "colori. Sostituisce le due foto.",
                    color = Color.White, style = MaterialTheme.typography.bodySmall)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { capturing3d = true }, colors = ButtonDefaults.buttonColors(containerColor = HoloCyan),
                        shape = RoundedCornerShape(12.dp)) {
                        Text(if (frames3d == null) "Avvia la ripresa" else "Rifai", color = Color.Black)
                    }
                    if (frames3d != null) TextButton(onClick = { frames3d = null }) { Text("Togli", color = HoloCyan) }
                }
            }
        }

        if (frames3d == null) Text("Foto", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
        if (frames3d == null) Text("In piedi, braccia leggermente aperte, luce frontale, abiti aderenti o costume. " +
            "Una di fronte e una di lato. Facoltative: senza foto si usano solo le misure.",
            style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        if (frames3d == null) Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            PhotoSlot("Fronte", front, Modifier.weight(1f), { takePhoto("front") }, { pick("front") }) { front = null }
            PhotoSlot("Lato", side, Modifier.weight(1f), { takePhoto("side") }, { pick("side") }) { side = null }
        }

        Text("Misure", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("m" to "Uomo", "f" to "Donna").forEach { (k, l) ->
                FilterChip(selected = sex == k, onClick = { sex = k }, label = { Text(l) },
                    colors = FilterChipDefaults.filterChipColors(selectedContainerColor = OrangeSoft))
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Num("Età", age, Modifier.weight(1f), decimal = false) { age = it }
            Num("Altezza (cm)", height, Modifier.weight(1f)) { height = it }
            Num("Peso (kg)", weight, Modifier.weight(1f)) { weight = it }
        }
        Text("Col metro da sarta, rilassato: vita all'altezza dell'ombelico, collo sotto il pomo d'Adamo" +
            if (sex == "f") ", fianchi nel punto più largo." else ".",
            style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Num("Vita (cm)", waist, Modifier.weight(1f)) { waist = it }
            Num("Collo (cm)", neck, Modifier.weight(1f)) { neck = it }
            Num(if (sex == "f") "Fianchi (cm)" else "Fianchi (facolt.)", hip, Modifier.weight(1f)) { hip = it }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Num("Anni di allenamento", years, Modifier.weight(1f)) { years = it }
            Num("Grasso % bilancia (facolt.)", bia, Modifier.weight(1f)) { bia = it }
        }

        Text("Attività quotidiana", style = MaterialTheme.typography.titleSmall)
        Chips(listOf("sedentario" to "Sedentaria", "leggero" to "Leggera", "moderato" to "Moderata",
            "intenso" to "Intensa", "molto_intenso" to "Molto intensa"), activity) { activity = it }
        Text("Obiettivo", style = MaterialTheme.typography.titleSmall)
        Chips(listOf("dimagrire" to "Dimagrire", "massa" to "Più massa", "ricomposizione" to "Ricomposizione",
            "mantenimento" to "Mantenere"), goal) { goal = it }

        if (front != null || side != null || frames3d != null) Row(verticalAlignment = Alignment.CenterVertically) {
            Checkbox(consent, { consent = it }, colors = CheckboxDefaults.colors(checkedColor = Orange))
            Text("Invio le foto al mio server per la stima; restano lì finché non le cancello.",
                style = MaterialTheme.typography.bodySmall)
        }

        val req = runCatching {
            BodyScanRun(sex = sex, age = age.toInt(), heightCm = height.toFloat(), weightKg = weight.toFloat(),
                waistCm = waist.toFloatOrNull(), neckCm = neck.toFloatOrNull(), hipCm = hip.toFloatOrNull(),
                activity = activity, goal = goal, trainingYears = years.toFloatOrNull() ?: 0f,
                biaBf = bia.toFloatOrNull())
        }.getOrNull()?.takeIf { it.sex.isNotEmpty() && it.age in 14..100 && it.heightCm in 120f..230f &&
            it.weightKg in 30f..300f && (it.biaBf != null || (it.waistCm != null && it.neckCm != null &&
            (it.sex == "m" || it.hipCm != null))) }
        val photosOk = (front == null && side == null && frames3d == null) || consent
        Button(
            onClick = {
                val r = req ?: return@Button
                scope.launch {
                    val (fb, sb) = withContext(Dispatchers.Default) {
                        front?.let { b64(it) } to side?.let { b64(it) }
                    }
                    val f3 = frames3d
                    vm.runBodyScan(if (f3 != null) r.copy(frames = f3) else r.copy(front = fb, side = sb))
                }
            },
            enabled = req != null && photosOk && !running,
            colors = ButtonDefaults.buttonColors(containerColor = Orange),
            shape = RoundedCornerShape(14.dp), modifier = Modifier.fillMaxWidth().height(50.dp),
        ) {
            if (running) {
                CircularProgressIndicator(Modifier.size(20.dp), color = Color.White, strokeWidth = 2.dp)
                Spacer(Modifier.width(10.dp)); Text("Analizzo…")
            } else Text("Analizza", fontWeight = FontWeight.SemiBold)
        }
        if (running && frames3d != null) Text("Ricostruisco il tuo corpo in 3D: può servire un minuto.",
            style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        if (req == null) Text("Servono sesso, età, altezza, peso e vita e collo (anche i fianchi per le donne), " +
            "oppure il grasso % della bilancia.", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        (state as? BodyScanState.Failed)?.let { Text(it.message, color = Danger) }
        Spacer(Modifier.height(12.dp))
    }
    if (capturing3d) BodyCapture(onDone = { frames3d = it; capturing3d = false }, onDismiss = { capturing3d = false })
}

@Composable
private fun PhotoSlot(label: String, bmp: Bitmap?, modifier: Modifier, onCamera: () -> Unit, onGallery: () -> Unit,
                      onClear: () -> Unit) {
    Column(modifier, horizontalAlignment = Alignment.CenterHorizontally) {
        Box(Modifier.fillMaxWidth().aspectRatio(0.66f).clip(RoundedCornerShape(14.dp)).background(OrangeSoft)
            .border(1.dp, Orange.copy(alpha = .3f), RoundedCornerShape(14.dp)), contentAlignment = Alignment.Center) {
            if (bmp != null) {
                Image(bmp.asImageBitmap(), label, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
                IconButton(onClick = onClear, modifier = Modifier.align(Alignment.TopEnd)) {
                    Icon(Icons.Outlined.Close, "Togli", tint = Color.White)
                }
            } else Text(label, color = TextSecondary)
        }
        Row {
            IconButton(onClick = onCamera) { Icon(Icons.Outlined.PhotoCamera, "Scatta $label", tint = Orange) }
            IconButton(onClick = onGallery) { Icon(Icons.Outlined.PhotoLibrary, "Galleria $label", tint = Orange) }
        }
    }
}

@Composable
private fun Num(label: String, value: String, modifier: Modifier, decimal: Boolean = true, onChange: (String) -> Unit) {
    OutlinedTextField(value, {
        onChange(it.replace(',', '.').filter { c -> c.isDigit() || (decimal && c == '.') }.take(5))
    }, label = { Text(label, maxLines = 1) }, singleLine = true, modifier = modifier,
        keyboardOptions = KeyboardOptions(keyboardType = if (decimal) KeyboardType.Decimal else KeyboardType.Number))
}

@OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
private fun Chips(options: List<Pair<String, String>>, selected: String, onSelect: (String) -> Unit) {
    androidx.compose.foundation.layout.FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        options.forEach { (k, l) ->
            FilterChip(selected = selected == k, onClick = { onSelect(k) }, label = { Text(l) },
                colors = FilterChipDefaults.filterChipColors(selectedContainerColor = OrangeSoft))
        }
    }
}

// ---------------------------------------------------------------- risultato

@Composable
private fun ScanResult(vm: MainViewModel, s: BodyScan, settings: AppSettings?, text: String?, onDelete: () -> Unit) {
    val context = LocalContext.current
    var target by remember { mutableStateOf(false) }
    var pyramid by remember { mutableStateOf(false) }
    var confirm by remember { mutableStateOf(false) }
    val real = "avatar_reale.glb" in s.files
    val wanted = (if (real) listOf("avatar_reale.glb", "avatar_reale_obiettivo.glb")
                  else listOf("avatar_oggi.glb", "avatar_obiettivo.glb")).filter { it in s.files }
    var glbTry by remember { mutableStateOf(0) }
    // null = in download; lista vuota = niente avatar o download non riuscito (lo si dice, con "Riprova")
    val glbs by produceState<List<File>?>(null, s.id, settings?.authToken, glbTry) {
        value = null
        val st = settings ?: return@produceState
        value = wanted.mapNotNull { ModelFiles.downloadBody(context, st, s.id, it) }
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        // ologramma
        Box(Modifier.fillMaxWidth().height(420.dp).background(HoloDark)) {
            val files = glbs
            if (files == null) CircularProgressIndicator(Modifier.align(Alignment.Center), color = HoloCyan)
            else if (files.isEmpty()) Column(Modifier.align(Alignment.Center).padding(24.dp),
                horizontalAlignment = Alignment.CenterHorizontally) {
                Text(if (wanted.isEmpty()) "Questa scansione non ha un avatar 3D."
                     else "Non riesco a scaricare l'avatar 3D dal server.",
                    color = HoloCyan, style = MaterialTheme.typography.bodyMedium)
                if (wanted.isNotEmpty()) TextButton(onClick = { glbTry++ }) { Text("Riprova", color = HoloCyan) }
            }
            else Model3DView(files, holo = true, modifier = Modifier.fillMaxSize(),
                labels = listOf("Oggi", "Obiettivo"), showSecond = target, hud = bodyHud(s))
            Row(Modifier.align(Alignment.BottomCenter).padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
                listOf(false to "Oggi", true to "Obiettivo").forEach { (t, l) ->
                    FilterChip(selected = target == t, onClick = { target = t }, label = { Text(l, color = HoloCyan) },
                        colors = FilterChipDefaults.filterChipColors(selectedContainerColor = HoloCyan.copy(alpha = .18f)),
                        modifier = Modifier.padding(horizontal = 4.dp))
                }
                IconButton(enabled = !files.isNullOrEmpty(), onClick = { pyramid = true }) {
                    Icon(Icons.Outlined.ChangeHistory, "Piramide olografica", tint = HoloCyan)
                }
            }
        }
        Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            text?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
            Section("Oggi") {
                Stat("Grasso", s.bodyFat?.let { "${f1(it)} %" })
                Stat("Massa grassa", s.fatKg?.let { "${f1(it)} kg" })
                Stat("Massa magra", s.leanKg?.let { "${f1(it)} kg" })
                Stat("BMI", s.bmi?.let(::f1))
                Stat("Fabbisogno", s.tdee?.let { "$it kcal" })
            }
            s.plan?.let { p ->
                Section("Obiettivo: ${p.obiettivo ?: ""}") {
                    Stat("Grasso obiettivo", p.grasso_obiettivo_percento?.let { "${f1(it)} %" })
                    Stat("Grasso da perdere", p.grasso_da_perdere_kg?.let { "${f1(it)} kg" })
                    Stat("Peso obiettivo", p.peso_obiettivo_kg?.let { "${f1(it)} kg" })
                    Stat("Muscolo possibile", p.muscolo_al_mese_kg?.let { "${f1(it)} kg al mese" })
                    Stat("Calorie", p.calorie_giorno?.let { "$it kcal al giorno" })
                    Stat("Proteine", p.proteine_g_giorno?.let { "$it g al giorno" })
                    Stat("Ritmo", p.ritmo_kg_settimana?.let { "${f1(it)} kg a settimana" })
                    Stat("Tempo stimato", p.settimane_stimate?.let { "$it settimane" })
                    p.nota?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = TextSecondary) }
                }
            }
            s.delta?.let { d ->
                Section("Dalla scansione precedente" + (d["giorni"]?.let { " (${it.toInt()} giorni)" } ?: "")) {
                    Stat("Peso", d["peso_kg"]?.let { signed(it) + " kg" })
                    Stat("Grasso", d["grasso_percento"]?.let { signed(it) + " punti" })
                    Stat("Massa magra", d["massa_magra_kg"]?.let { signed(it) + " kg" })
                    Stat("Vita", d["vita_cm"]?.let { signed(it) + " cm" })
                }
            }
            s.vision?.let { v ->
                if (v.priorita_allenamento.isNotEmpty() || v.postura.isNotEmpty() || v.sviluppo_muscolare.isNotEmpty())
                    Section("Dalla foto") {
                        v.sviluppo_muscolare.forEach { (k, x) -> Stat(k, x) }
                        v.priorita_allenamento.forEach { Text("• $it", style = MaterialTheme.typography.bodySmall) }
                        v.postura.forEach { Text("↳ $it", style = MaterialTheme.typography.bodySmall) }
                    }
            }
            s.scan3d?.let { d ->
                Section("Scansione 3D" + (d.motore?.let { if (it == "gpu") " · alta qualità" else "" } ?: "")) {
                    Stat("Fotogrammi usati", d.fotogrammi_del_giro?.toString())
                    Stat("Altezza ricostruita", d.altezza_ricostruita_cm?.let { "${f1(it)} cm" })
                    d.circonferenze_sagoma_cm.forEach { (k, v) -> Stat("${k.replaceFirstChar { it.uppercase() }} (sagoma)", "${f1(v)} cm") }
                    d.nota?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = TextSecondary) }
                }
            }
            s.warnings.forEach { Text("⚠ $it", style = MaterialTheme.typography.bodySmall, color = Danger) }
            val photos = listOf("foto_fronte.jpg", "foto_lato.jpg", "confronto.png").filter { it in s.files }
            if (photos.isNotEmpty() && settings != null) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                photos.forEach { f -> AuthImage(settings, s.id, f, Modifier.weight(1f)) }
            }
            Text("Stime da allenatore (formula della Marina USA, bilancia se c'è, controllo sulla foto). " +
                "Per problemi di salute o disturbi alimentari parlane con un medico.",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            HorizontalDivider()
            TextButton(onClick = { confirm = true }) {
                Icon(Icons.Outlined.DeleteOutline, null, tint = Danger)
                Text(" Cancella questa scansione e le foto", color = Danger)
            }
        }
    }
    glbs?.firstOrNull()?.let { f ->
        if (pyramid) PyramidDialog(if (target) glbs?.getOrNull(1) ?: f else f, onClose = { pyramid = false })
    }
    if (confirm) AlertDialog(
        onDismissRequest = { confirm = false },
        title = { Text("Cancellare la scansione?") },
        text = { Text("Foto, avatar e numeri di questa scansione spariscono dal server.") },
        confirmButton = { TextButton(onClick = {
            confirm = false; ModelFiles.forgetBody(context, s.id); onDelete()
        }) { Text("Cancella", color = Danger) } },
        dismissButton = { TextButton(onClick = { confirm = false }) { Text("Annulla") } },
    )
}

@Composable
private fun AuthImage(settings: AppSettings, scanId: Long, file: String, modifier: Modifier) {
    val context = LocalContext.current
    val url = ModelFiles.bodyUrl(settings, scanId, file) ?: return
    AsyncImage(
        model = ImageRequest.Builder(context).data(url)
            .addHeader("Authorization", "Bearer ${settings.authToken}")
            .memoryCacheKey("body-$scanId-$file").diskCacheKey("body-$scanId-$file").crossfade(true).build(),
        contentDescription = file,
        contentScale = ContentScale.Crop,
        modifier = modifier.aspectRatio(if (file.endsWith(".png")) 1.58f else 0.66f).clip(RoundedCornerShape(10.dp)),
    )
}

@Composable
private fun Section(title: String, content: @Composable () -> Unit) {
    Surface(color = OrangeSoft, shape = RoundedCornerShape(14.dp), modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(title, fontWeight = FontWeight.SemiBold)
            content()
        }
    }
}

@Composable
private fun Stat(label: String, value: String?) {
    if (value == null) return
    Row(Modifier.fillMaxWidth()) {
        Text(label, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium, color = TextSecondary)
        Text(value, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
    }
}

/** Pannelli dell'HUD: a sinistra oggi, a destra l'obiettivo. */
private fun bodyHud(s: BodyScan): String {
    val p = s.plan
    val left = listOfNotNull(
        s.bodyFat?.let { "Grasso ${f1(it)} %" }, s.leanKg?.let { "Massa magra ${f1(it)} kg" },
        s.fatKg?.let { "Massa grassa ${f1(it)} kg" }, s.bmi?.let { "BMI ${f1(it)}" }, s.tdee?.let { "Fabbisogno $it kcal" },
    ) + (s.vision?.priorita_allenamento?.take(2)?.map { "Priorità: $it" } ?: emptyList())
    val right = listOfNotNull(
        p?.obiettivo?.let { "Obiettivo: $it" },
        p?.grasso_obiettivo_percento?.let { "Grasso ${f1(it)} %" },
        p?.grasso_da_perdere_kg?.let { "−${f1(it)} kg di grasso" },
        p?.muscolo_al_mese_kg?.let { "+${f1(it)} kg muscolo/mese" },
        p?.calorie_giorno?.let { "$it kcal al giorno" },
        p?.proteine_g_giorno?.let { "Proteine $it g" },
        p?.settimane_stimate?.let { "$it settimane" },
    )
    return com.alfred.app.ui.components.hudJson("Scansione corporea", left, right)
}

private fun b64(bmp: Bitmap) = android.util.Base64.encodeToString(FoodImages.jpeg(bmp), android.util.Base64.NO_WRAP)
private fun day(ms: Long) = SimpleDateFormat("d MMM yyyy", Locale.ITALY).format(Date(ms))
private fun f1(v: Float) = if (v % 1f == 0f) v.toInt().toString() else String.format(Locale.ITALIAN, "%.1f", v)
private fun signed(v: Float) = (if (v > 0) "+" else "") + f1(v)

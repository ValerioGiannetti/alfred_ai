package com.alfred.app.ui.components

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.webkit.WebView
import android.webkit.WebViewClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ChangeHistory
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material.icons.outlined.ViewInAr
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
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
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.FileProvider
import androidx.webkit.WebViewAssetLoader
import coil.compose.AsyncImage
import coil.request.ImageRequest
import com.alfred.app.data.AppSettings
import com.alfred.app.net.ProjectModel
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.TextSecondary
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.util.concurrent.TimeUnit

/**
 * Modelli 3D dell'Officina. I file stanno sul server (/files/cad/{id}/{nome}) e si scaricano con lo stesso token
 * del WebSocket: la tavola PNG come miniatura, il GLB per il visore (model-viewer dentro una WebView, incluso
 * nell'app: funziona senza Internet), STL e STEP da condividere con lo slicer o con un altro CAD.
 */
object ModelFiles {
    private val http = OkHttpClient.Builder().callTimeout(60, TimeUnit.SECONDS).build()

    /** wss://host:porta/ws/agent → https://host:porta */
    fun base(serverUrl: String): String? {
        val u = serverUrl.trim()
        val scheme = when {
            u.startsWith("wss://") -> "https://"
            u.startsWith("ws://") -> "http://"
            else -> return null
        }
        val host = u.substringAfter("://").substringBefore("/")
        return if (host.isEmpty()) null else scheme + host
    }

    fun url(s: AppSettings, m: ProjectModel, file: String): String? = base(s.serverUrl)?.let { "$it/files/cad/${m.id}/$file" }

    /** File di una scansione del corpo (foto, avatar, tavola): solo con il token dell'utente. */
    fun bodyUrl(s: AppSettings, scanId: Long, file: String): String? =
        base(s.serverUrl)?.let { "$it/files/body/$scanId/$file" }

    /** Scarica (una volta per versione) nella cache dell'app. */
    suspend fun download(context: Context, s: AppSettings, m: ProjectModel, file: String): File? {
        val url = url(s, m, file) ?: return null
        return fetch(context, s, url, "${m.id}-${m.updated}-$file", stalePrefix = "${m.id}-", staleSuffix = "-$file")
    }

    /** Avatar del corpo: nella stessa cartella dei modelli (la WebView li legge da lì). */
    suspend fun downloadBody(context: Context, s: AppSettings, scanId: Long, file: String): File? {
        val url = bodyUrl(s, scanId, file) ?: return null
        return fetch(context, s, url, "corpo-$scanId-$file")
    }

    private suspend fun fetch(
        context: Context, s: AppSettings, url: String, name: String,
        stalePrefix: String? = null, staleSuffix: String? = null,
    ): File? = withContext(Dispatchers.IO) {
        val dir = File(context.cacheDir, "modelli").apply { mkdirs() }
        val f = File(dir, name)
        if (f.exists() && f.length() > 0) return@withContext f
        // si scarica in un file temporaneo e si rinomina solo a download completo: un file troncato (rete caduta a
        // metà) non deve finire in cache, altrimenti il visore lo riapre rotto a ogni apertura
        val tmp = File(dir, "$name.part")
        runCatching {
            http.newCall(Request.Builder().url(url).header("Authorization", "Bearer ${s.authToken}").build())
                .execute().use { r ->
                    if (!r.isSuccessful) {
                        android.util.Log.w("AlfredHolo", "Download non riuscito: HTTP ${r.code} per $url")
                        return@runCatching null
                    }
                    val body = r.body ?: return@runCatching null
                    val expected = body.contentLength()
                    tmp.outputStream().use { out -> body.byteStream().copyTo(out) }
                    if (tmp.length() == 0L || (expected > 0 && tmp.length() != expected)) {
                        android.util.Log.w("AlfredHolo", "Download incompleto (${tmp.length()}/$expected byte): $url")
                        tmp.delete()
                        return@runCatching null
                    }
                    if (stalePrefix != null && staleSuffix != null)
                        dir.listFiles { x -> x.name.startsWith(stalePrefix) && x.name.endsWith(staleSuffix) }
                            ?.forEach { it.delete() }                          // versioni vecchie
                    if (!tmp.renameTo(f)) { tmp.copyTo(f, overwrite = true); tmp.delete() }
                    f
                }
        }.onFailure {
            android.util.Log.w("AlfredHolo", "Download non riuscito: ${it.javaClass.simpleName} ${it.message} per $url")
            tmp.delete()
        }.getOrNull()
    }

    /** PDF dello Studio (dispensa del corso o scheda di esercizi): sempre nuovo, perché cambia con lezioni ed esercizi. */
    suspend fun downloadStudyPdf(context: Context, s: AppSettings, p: com.alfred.app.net.StudyPdf): File? {
        val q = "kind=${p.kind}&solutions=${p.solutions}" +
            (if (p.topics.isNotEmpty()) "&topics=" + p.topics.joinToString(",") else "")
        val url = base(s.serverUrl)?.let { "$it/files/study/${p.pathId}.pdf?$q" } ?: return null
        File(context.cacheDir, "modelli").listFiles { x -> x.name.startsWith("studio-${p.pathId}-${p.kind}-") }
            ?.forEach { it.delete() }
        return fetch(context, s, url, "studio-${p.pathId}-${p.kind}-${System.currentTimeMillis()}.pdf")
    }

    /** PDF di un piano di business: generato dal server dalle ipotesi salvate, sempre nuovo. */
    suspend fun downloadBusinessPdf(context: Context, s: AppSettings, b: com.alfred.app.net.BusinessPlan): File? {
        val url = base(s.serverUrl)?.let { "$it/files/business/${b.id}.pdf" } ?: return null
        File(context.cacheDir, "modelli").listFiles { x -> x.name.startsWith("business-${b.id}-") }?.forEach { it.delete() }
        return fetch(context, s, url, "business-${b.id}-${System.currentTimeMillis()}.pdf")
    }

    /** Il progetto KiCad di un circuito stampato (zip), una volta per versione. */
    suspend fun downloadPcb(context: Context, s: AppSettings, b: com.alfred.app.net.ProjectPcb): File? {
        val url = base(s.serverUrl)?.let { "$it/files/pcb/${b.id}.zip" } ?: return null
        return fetch(context, s, url, "pcb-${b.id}-${b.updated}.zip", stalePrefix = "pcb-${b.id}-", staleSuffix = ".zip")
    }

    /** Cancella dalla cache i file di una scansione del corpo (dopo l'eliminazione sul server). */
    fun forgetBody(context: Context, scanId: Long?) {
        File(context.cacheDir, "modelli").listFiles { x ->
            x.name.startsWith(if (scanId == null) "corpo-" else "corpo-$scanId-")
        }?.forEach { it.delete() }
    }
}

/** Miniatura: la tavola con le viste, fatta dal server. */
@Composable
fun ModelThumbnail(m: ProjectModel, settings: AppSettings?, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    Box(modifier.background(Color.White), contentAlignment = Alignment.Center) {
        val s = settings
        val url = s?.let { ModelFiles.url(it, m, "tavola.png") }
        if (s == null || url == null) CircularProgressIndicator(color = Orange, strokeWidth = 2.dp)
        else AsyncImage(
            model = ImageRequest.Builder(context).data(url)
                .addHeader("Authorization", "Bearer ${s.authToken}")
                .memoryCacheKey("cad-${m.id}-${m.updated}").diskCacheKey("cad-${m.id}-${m.updated}")
                .crossfade(true).build(),
            contentDescription = m.title,
            contentScale = ContentScale.Crop,
            modifier = Modifier.fillMaxSize(),
        )
    }
}

/** Visore 3D a tutto schermo: un dito ruota, due dita ingrandiscono e spostano. */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun ModelViewer(
    m: ProjectModel, settings: AppSettings?, onClose: () -> Unit, onDelete: () -> Unit,
    /** Apertura dalla chat a costruzione finita: subito ologramma in modalità costruzione. */
    startHolo: Boolean = false, startMode: String = "holo",
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var confirm by remember { mutableStateOf(false) }
    var menu by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var holo by remember { mutableStateOf(startHolo) }
    var mode by remember { mutableStateOf(startMode) }
    var evolution by remember { mutableStateOf(false) }
    val prev by produceState<File?>(null, m.id, m.updated) {
        value = if ("versione_precedente.glb" in m.files && settings != null)
            ModelFiles.download(context, settings, m, "versione_precedente.glb") else null
    }
    var pyramid by remember { mutableStateOf(false) }
    // download del modello: se non riesce (server irraggiungibile, 401/404) lo si dice e si può riprovare,
    // invece di lasciare la rotellina a girare per sempre
    var glbTry by remember { mutableStateOf(0) }
    var glbFailed by remember { mutableStateOf(false) }
    val glb by produceState<File?>(null, m.id, m.updated, glbTry, settings) {
        value = null
        glbFailed = false
        val s = settings ?: return@produceState
        val f = ModelFiles.download(context, s, m, "modello.glb")
        value = f
        glbFailed = f == null
    }

    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Column(Modifier.fillMaxSize().background(Color.White)) {
            Row(
                Modifier.fillMaxWidth().statusBarsPadding().padding(horizontal = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = onClose) { Icon(Icons.Outlined.Close, "Chiudi") }
                Column(Modifier.weight(1f)) {
                    Text(m.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                        maxLines = 1)
                    Text("v${m.version} · ${m.material.uppercase()}" +
                        (m.size?.let { s -> " · ${s.joinToString(" × ") { fmt(it) }} mm" } ?: "") +
                        (m.mass?.let { " · ${fmt(it)} g" } ?: ""),
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary, maxLines = 1)
                }
                Box {
                    IconButton(enabled = settings != null && !busy, onClick = { menu = true }) {
                        if (busy) CircularProgressIndicator(Modifier.size(20.dp), color = Orange, strokeWidth = 2.dp)
                        else Icon(Icons.Outlined.Share, "Condividi i file")
                    }
                    DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                        // prima il pacchetto per il negozio di stampa, poi i singoli file
                        m.files.filter { it == "stampa.zip" || it == "scheda_stampa.pdf" || it.endsWith(".stl") ||
                            it.endsWith(".step") || it == "tavola.png" }
                            .sortedBy { when (it) { "stampa.zip" -> 0; "scheda_stampa.pdf" -> 1; else -> 2 } }
                            .forEach { f ->
                                DropdownMenuItem(text = { Text(fileLabel(f)) }, onClick = {
                                    menu = false
                                    val s = settings ?: return@DropdownMenuItem
                                    scope.launch {
                                        busy = true
                                        ModelFiles.download(context, s, m, f)?.let { share(context, m, f, it) }
                                        busy = false
                                    }
                                })
                            }
                    }
                }
                IconButton(onClick = { holo = !holo }) {
                    Icon(Icons.Outlined.ViewInAr, "Ologramma", tint = if (holo) HoloCyan else TextSecondary)
                }
                IconButton(enabled = glb != null, onClick = { pyramid = true }) {
                    Icon(Icons.Outlined.ChangeHistory, "Piramide olografica")
                }
                IconButton(onClick = { confirm = true }) { Icon(Icons.Outlined.DeleteOutline, "Elimina", tint = Danger) }
            }
            Box(Modifier.weight(1f).fillMaxWidth().background(if (holo) HoloDark else Color.White)) {
                val file = glb
                if (file == null && glbFailed) Column(Modifier.align(Alignment.Center).padding(24.dp),
                    horizontalAlignment = Alignment.CenterHorizontally) {
                    Text("Non riesco a scaricare il modello 3D dal server.",
                        color = if (holo) HoloCyan else TextSecondary, style = MaterialTheme.typography.bodyMedium)
                    Text("Controlla la connessione e l'indirizzo del server nelle Impostazioni.",
                        color = if (holo) HoloCyan.copy(alpha = .7f) else TextSecondary,
                        style = MaterialTheme.typography.bodySmall)
                    TextButton(onClick = { glbTry++ }) { Text("Riprova", color = if (holo) HoloCyan else Orange) }
                }
                else if (file == null) CircularProgressIndicator(Modifier.align(Alignment.Center), color = Orange)
                else {
                    val pv = prev
                    val two = holo && pv != null
                    Model3DView(if (two) listOf(file, pv!!) else listOf(file), holo = holo,
                        modifier = Modifier.fillMaxSize(),
                        labels = if (two) listOf("v${m.version}", "v${m.version - 1}") else listOf(m.title),
                        showSecond = two && evolution, hud = cadHud(m), mode = mode)
                }
                if (holo && file != null) Row(
                    Modifier.align(Alignment.BottomCenter).padding(8.dp),
                    horizontalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(6.dp),
                ) {
                    listOf("holo" to "Ologramma", "build" to "Costruzione", "explode" to "Esploso").forEach { (k, l) ->
                        HoloChip(l, selected = mode == k && !evolution) { mode = k; evolution = false }
                    }
                    if (prev != null) HoloChip("v${m.version - 1} → v${m.version}", selected = evolution) {
                        evolution = !evolution; mode = "holo"
                    }
                }
            }
            Column(Modifier.fillMaxWidth().navigationBarsPadding().padding(horizontal = 16.dp, vertical = 10.dp)) {
                m.parts.forEach { p ->
                    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(vertical = 2.dp)) {
                        Box(Modifier.size(10.dp).clip(CircleShape).background(parseColor(p.color)))
                        Text("  ${p.name}" + (p.size?.let { s -> " · ${s.joinToString("×") { fmt(it) }} mm" } ?: "") +
                            (p.mass?.let { " · ${fmt(it)} g" } ?: "") +
                            (p.orientation?.let { " · stampa $it" } ?: ""),
                            style = MaterialTheme.typography.bodySmall)
                    }
                }
                m.warnings.forEach { w ->
                    Text("⚠ $w", style = MaterialTheme.typography.bodySmall, color = Danger)
                }
                m.folder?.let {
                    Spacer(Modifier.height(4.dp))
                    Text("Sul server: $it/ (STL per lo slicer, STEP per altri CAD)",
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                }
            }
        }
    }
    glb?.let { f -> if (pyramid) PyramidDialog(f, onClose = { pyramid = false }) }
    if (confirm) AlertDialog(
        onDismissRequest = { confirm = false },
        title = { Text("Eliminare il modello «${m.title}»?") },
        text = { Text("Puoi sempre chiedere all'Officina di rifarlo: lo script resta nella conversazione.") },
        confirmButton = { TextButton(onClick = { confirm = false; onDelete() }) { Text("Elimina", color = Danger) } },
        dismissButton = { TextButton(onClick = { confirm = false }) { Text("Annulla") } },
    )
}

val HoloDark = Color(0xFF050B14)
val HoloCyan = Color(0xFF5FE3FF)

/**
 * Visore 3D. Con [holo] i materiali diventano azzurri, traslucidi e luminosi su fondo scuro, con linee di
 * scansione e rotazione lenta. Con due file (es. corpo oggi e obiettivo) [showSecond] passa dall'uno all'altro.
 */
@Composable
fun Model3DView(
    files: List<File>, holo: Boolean, modifier: Modifier = Modifier,
    labels: List<String> = emptyList(), showSecond: Boolean = false,
    /** Pannelli dell'HUD (solo in [holo]): {"title": …, "left": […], "right": […]}. */
    hud: String? = null,
    /** Solo in [holo]: holo | build (costruzione animata) | explode (vista esplosa). */
    mode: String = "holo",
) {
    if (files.isEmpty()) return
    val q = buildString {
        append("src=/modelli/").append(files[0].name)
        files.getOrNull(1)?.let { append("&src2=/modelli/").append(it.name) }
        labels.getOrNull(0)?.let { append("&label=").append(android.net.Uri.encode(it)) }
        labels.getOrNull(1)?.let { append("&label2=").append(android.net.Uri.encode(it)) }
        if (holo) hud?.let { append("&hud=").append(android.net.Uri.encode(it)) }
        if (holo) append("&mode=").append(mode)          // modo iniziale; poi si cambia senza ricaricare
    }
    // con l'ologramma: three.js con shader e HUD stile Jarvis; senza: model-viewer con ombre e materiali veri.
    // Se il motore dell'ologramma non parte su questo telefono (niente WebGL 2, WebView vecchia…) si ripiega
    // sull'ologramma semplice di model-viewer, che funziona ovunque funzioni il visore normale.
    // il ripiego vale per QUESTA apertura: alla prossima si riprova l'ologramma 3D (una volta lenta non basta a
    // spegnerlo per sempre); dal ripiego si può anche riprovare subito
    var simple by remember { mutableStateOf(false) }
    val page = when {
        !holo -> "viewer.html"
        simple -> "viewer.html"
        else -> "holo3d.html"
    }
    val query = if (holo && simple) q.substringBefore("&hud=").substringBefore("&mode=") + "&holo=1" else q
    // la pagina si ricarica quando cambiano file o stile; il passaggio oggi/obiettivo avviene senza ricaricare
    androidx.compose.runtime.key(page + query.substringBefore("&mode=")) {
        var web by remember { mutableStateOf<WebView?>(null) }
        var loaded by remember { mutableStateOf(false) }
        Box(modifier) {
            AndroidView(
                modifier = Modifier.fillMaxSize(),
                factory = { ctx ->
                    viewerWebView(ctx, files[0].parentFile!!, "$page?$query", if (holo) HoloDark else Color.White) {
                        loaded = true
                    }.also { web = it }
                },
                onRelease = { it.destroy() },
            )
            if (holo && simple) Row(
                Modifier.align(Alignment.TopCenter).padding(6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("Ologramma semplice" + (HoloSupport.reason.takeIf { it.isNotEmpty() }?.let { ": $it" } ?: ""),
                    color = HoloCyan.copy(alpha = .7f), style = MaterialTheme.typography.labelSmall)
                TextButton(onClick = { HoloSupport.reset(); simple = false }) {
                    Text("Riprova 3D", color = HoloCyan, style = MaterialTheme.typography.labelSmall)
                }
            }
        }
        // controllo: entro 20 s il modello deve essere visibile, altrimenti si ripiega (telefoni lenti: la prima
        // compilazione degli shader può richiedere parecchi secondi)
        androidx.compose.runtime.LaunchedEffect(loaded, page) {
            if (!loaded || page != "holo3d.html") return@LaunchedEffect
            repeat(40) {
                kotlinx.coroutines.delay(500)
                val state = kotlinx.coroutines.CompletableDeferred<String>()
                web?.evaluateJavascript("(window.__holoOk ? 'ok' : '') + '|' + (window.__holoErr || '')") {
                    state.complete(it ?: "")
                } ?: return@LaunchedEffect
                val v = state.await().trim('"')
                if (v.startsWith("ok")) return@LaunchedEffect
                val err = v.substringAfter('|')
                if (err.isNotEmpty()) {
                    android.util.Log.w("AlfredHolo", "Ologramma 3D non disponibile: $err")
                    HoloSupport.fail(err)
                    simple = true
                    return@LaunchedEffect
                }
            }
            android.util.Log.w("AlfredHolo", "Ologramma 3D: modello non visibile dopo 20 s")
            HoloSupport.fail("il modello non si è caricato")
            simple = true
        }
        androidx.compose.runtime.LaunchedEffect(mode, loaded) {
            if (loaded && holo) web?.evaluateJavascript("window.setMode && setMode('$mode')", null)
        }
        androidx.compose.runtime.LaunchedEffect(showSecond, loaded) {
            if (loaded && files.size > 1) web?.evaluateJavascript(
                "window.showModel && showModel(${if (showSecond) 1 else 0})", null)
        }
    }
}

/**
 * Ologramma a piramide (Pepper's ghost): quattro viste su fondo nero. Si appoggia sullo schermo una piramide
 * trasparente con la punta in basso; schermo al massimo e stanza buia. Tocco lungo per uscire.
 */
@Composable
fun PyramidDialog(glb: File, onClose: () -> Unit) {
    Dialog(onDismissRequest = onClose,
        properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        val view = androidx.compose.ui.platform.LocalView.current
        androidx.compose.runtime.DisposableEffect(Unit) {
            view.keepScreenOn = true
            // schermo intero vero: senza barre di stato e di navigazione, anche sotto la fotocamera nel bordo.
            // Così il centro delle quattro viste è il centro fisico dello schermo, dove poggia la piramide.
            val window = (view.parent as? androidx.compose.ui.window.DialogWindowProvider)?.window
            if (window != null) {
                window.setLayout(android.view.ViewGroup.LayoutParams.MATCH_PARENT,
                    android.view.ViewGroup.LayoutParams.MATCH_PARENT)
                androidx.core.view.WindowCompat.setDecorFitsSystemWindows(window, false)
                androidx.core.view.WindowInsetsControllerCompat(window, view).apply {
                    hide(androidx.core.view.WindowInsetsCompat.Type.systemBars())
                    systemBarsBehavior =
                        androidx.core.view.WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                }
                window.attributes = window.attributes.apply {
                    if (android.os.Build.VERSION.SDK_INT >= 28) layoutInDisplayCutoutMode =
                        android.view.WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
                    screenBrightness = 1f              // luminosità al massimo: l'immagine riflessa è debole
                }
            }
            onDispose { view.keepScreenOn = false }
        }
        Box(Modifier.fillMaxSize().background(Color.Black)) {
            AndroidView(
                modifier = Modifier.fillMaxSize(),
                factory = { ctx ->
                    viewerWebView(ctx, glb.parentFile!!, "holo3d.html?pyramid=1&src=/modelli/${glb.name}", Color.Black) {}
                        .apply { setOnLongClickListener { onClose(); true } }
                },
                onRelease = { it.destroy() },
            )
            IconButton(onClick = onClose, modifier = Modifier.align(Alignment.TopEnd).padding(8.dp)) {
                Icon(Icons.Outlined.Close, "Chiudi", tint = Color(0xFF333333))
            }
            Text("Un dito sposta il centro · due dita ingrandiscono · doppio tocco azzera · tocco lungo esce",
                color = Color(0xFF3A3A3A), style = MaterialTheme.typography.labelSmall,
                modifier = Modifier.align(Alignment.BottomCenter).padding(12.dp))
        }
    }
}

/** WebView con model-viewer dagli asset; i GLB arrivano dalla cache tramite lo stesso dominio "finto" sicuro. */
/** Se il motore dell'ologramma (three.js, WebGL 2) non parte su questo telefono, non lo si riprova a ogni apertura. */
object HoloSupport {
    @Volatile var broken = false
        private set
    @Volatile var reason = ""
        private set

    fun fail(why: String) {
        broken = true
        reason = why.take(80)
    }

    fun reset() {
        broken = false
        reason = ""
    }
}

@SuppressLint("SetJavaScriptEnabled")
internal fun viewerWebView(ctx: Context, dir: File, page: String, bg: Color, onLoaded: () -> Unit): WebView {
    val loader = WebViewAssetLoader.Builder()
        .addPathHandler("/assets/", WebViewAssetLoader.AssetsPathHandler(ctx))
        .addPathHandler("/modelli/", WebViewAssetLoader.InternalStoragePathHandler(ctx, dir))
        .build()
    return WebView(ctx).apply {
        settings.javaScriptEnabled = true
        settings.allowFileAccess = false
        settings.allowContentAccess = false
        settings.domStorageEnabled = true      // la piramide ricorda la sua taratura (localStorage)
        setBackgroundColor(android.graphics.Color.argb(255, (bg.red * 255).toInt(), (bg.green * 255).toInt(),
            (bg.blue * 255).toInt()))
        // errori JavaScript nel Logcat (tag AlfredHolo): utile per capire perché un modello non si vede
        webChromeClient = object : android.webkit.WebChromeClient() {
            override fun onConsoleMessage(m: android.webkit.ConsoleMessage): Boolean {
                if (m.messageLevel() == android.webkit.ConsoleMessage.MessageLevel.ERROR ||
                    m.messageLevel() == android.webkit.ConsoleMessage.MessageLevel.WARNING)
                    android.util.Log.w("AlfredHolo", "${m.message()} (${m.sourceId()}:${m.lineNumber()})")
                return true
            }
        }
        webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? =
                loader.shouldInterceptRequest(request.url)

            override fun onPageFinished(view: WebView, url: String) {
                pushViewSize(view)
                onLoaded()
            }
        }
        // la pagina parte solo quando la WebView ha la sua misura vera: caricata prima (0×0) restava ferma su una
        // striscia, e l'ologramma non si vedeva. Ogni cambio di misura (rotazione, apertura animata) va alla pagina.
        val url = "https://appassets.androidplatform.net/assets/model3d/$page"
        var started = false
        addOnLayoutChangeListener { v, l, t, r, b, oldL, oldT, oldR, oldB ->
            if (r - l <= 1 || b - t <= 1) return@addOnLayoutChangeListener
            if (!started) {
                started = true
                (v as WebView).loadUrl(url)
            } else if (r - l != oldR - oldL || b - t != oldB - oldT) pushViewSize(v as WebView)
        }
    }
}

/** Passa alla pagina la misura vera della WebView, in pixel CSS (window.__alfredSize in holo3d.html). */
private fun pushViewSize(w: WebView) {
    val d = w.resources.displayMetrics.density
    if (w.width <= 1 || w.height <= 1) return
    w.evaluateJavascript("window.__alfredSize && window.__alfredSize(${w.width / d}, ${w.height / d})", null)
}

private suspend fun share(context: Context, m: ProjectModel, name: String, file: File) {
    val out = withContext(Dispatchers.IO) {
        val dir = File(context.cacheDir, "condivisi").apply { mkdirs() }
        File(dir, "${m.name}-$name").also { file.copyTo(it, overwrite = true) }
    }
    val uri = FileProvider.getUriForFile(context, "${context.packageName}.files", out)
    val type = when {
        name.endsWith(".png") -> "image/png"
        name.endsWith(".stl") -> "model/stl"
        name.endsWith(".step") -> "model/step"
        name.endsWith(".zip") -> "application/zip"
        name.endsWith(".pdf") -> "application/pdf"
        else -> "application/octet-stream"
    }
    val send = Intent(Intent.ACTION_SEND).apply {
        this.type = type
        putExtra(Intent.EXTRA_STREAM, uri)
        putExtra(Intent.EXTRA_SUBJECT, "${m.title} — $name")
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }
    context.startActivity(Intent.createChooser(send, "Invia $name").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
}

private fun fileLabel(f: String) = when {
    f == "stampa.zip" -> "Pacchetto per il negozio di stampa (ZIP)"
    f == "scheda_stampa.pdf" -> "Scheda di stampa (PDF)"
    f == "tavola.png" -> "Tavola (immagine)"
    f == "assieme.step" -> "STEP dell'assieme (per altri CAD)"
    f.endsWith(".stl") -> "STL di ${f.removeSuffix(".stl")} (per lo slicer)"
    else -> f
}

private fun fmt(v: Double) = if (v % 1.0 == 0.0) v.toInt().toString() else "%.1f".format(v).replace('.', ',')

private fun parseColor(hex: String?): Color = runCatching {
    Color(android.graphics.Color.parseColor(hex ?: "#3d4148"))
}.getOrDefault(Color(0xFF3D4148))

/** Pannelli dell'HUD per un modello dell'Officina: misure, massa, materiale, pezzi. */
private fun cadHud(m: ProjectModel): String {
    val left = buildList {
        add("Versione ${m.version}")
        add("Materiale ${m.material.uppercase()}")
        m.size?.let { s -> add("Ingombro ${s.joinToString(" × ") { fmt(it) }} mm") }
        m.mass?.let { add("Massa ${fmt(it)} g") }
    }
    val right = m.parts.take(6).map { p -> p.name + (p.mass?.let { " · ${fmt(it)} g" } ?: "") }
    val parts = m.parts.map { p ->
        p.name to listOfNotNull(p.size?.let { s -> s.joinToString(" × ") { fmt(it) } + " mm" },
            p.mass?.let { "${fmt(it)} g" }, p.orientation?.let { "stampa $it" }).joinToString(" · ")
    }
    return hudJson(m.title, left, right, parts)
}

/** JSON per i pannelli dell'HUD (titolo, colonna sinistra, colonna destra). */
fun hudJson(title: String, left: List<String>, right: List<String>,
            parts: List<Pair<String, String>> = emptyList()): String =
    kotlinx.serialization.json.buildJsonObject {
        put("title", kotlinx.serialization.json.JsonPrimitive(title))
        put("left", kotlinx.serialization.json.JsonArray(left.map { kotlinx.serialization.json.JsonPrimitive(it) }))
        put("right", kotlinx.serialization.json.JsonArray(right.map { kotlinx.serialization.json.JsonPrimitive(it) }))
        put("parts", kotlinx.serialization.json.JsonArray(parts.map { (n, t) ->
            kotlinx.serialization.json.buildJsonObject {
                put("name", kotlinx.serialization.json.JsonPrimitive(n))
                put("text", kotlinx.serialization.json.JsonPrimitive(t))
            }
        }))
    }.toString()

@Composable
private fun HoloChip(label: String, selected: Boolean, onClick: () -> Unit) {
    androidx.compose.material3.Surface(
        onClick = onClick, shape = androidx.compose.foundation.shape.RoundedCornerShape(50),
        color = if (selected) HoloCyan.copy(alpha = .22f) else Color.Transparent,
        border = androidx.compose.foundation.BorderStroke(1.dp, HoloCyan.copy(alpha = if (selected) 1f else .45f)),
    ) {
        Text(label, color = HoloCyan, style = MaterialTheme.typography.labelMedium,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp))
    }
}

/** Condivide un file già scaricato (email, WhatsApp, Drive…). */
/** Apre un file (es. un PDF) con l'app predefinita del telefono; senza un'app adatta lo condivide. */
fun openFile(context: Context, file: File, mime: String) {
    val uri = FileProvider.getUriForFile(context, "${context.packageName}.files", file)
    val view = Intent(Intent.ACTION_VIEW).apply {
        setDataAndType(uri, mime)
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
    }
    runCatching { context.startActivity(view) }.onFailure { shareFile(context, file, file.name, mime, file.name) }
}

fun shareFile(context: Context, file: File, name: String, mime: String, subject: String) {
    val dir = File(context.cacheDir, "condivisi").apply { mkdirs() }
    val out = File(dir, name).also { file.copyTo(it, overwrite = true) }
    val uri = FileProvider.getUriForFile(context, "${context.packageName}.files", out)
    val send = Intent(Intent.ACTION_SEND).apply {
        type = mime
        putExtra(Intent.EXTRA_STREAM, uri)
        putExtra(Intent.EXTRA_SUBJECT, subject)
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }
    context.startActivity(Intent.createChooser(send, "Invia $name").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
}

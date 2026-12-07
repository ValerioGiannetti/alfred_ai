package com.alfred.app.ui.training

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Matrix
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.VolumeOff
import androidx.compose.material.icons.automirrored.outlined.VolumeUp
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.outlined.Cameraswitch
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.alfred.app.training.CoachEvent
import com.alfred.app.training.CoachFrame
import com.alfred.app.training.ExerciseSpec
import com.alfred.app.training.Exercises
import com.alfred.app.training.Lm
import com.alfred.app.training.PoseFrame
import com.alfred.app.training.PoseTracker
import com.alfred.app.training.RepCounter
import com.alfred.app.training.SetSummary
import com.alfred.app.training.choosePoseView
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Online
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import com.alfred.app.voice.AlfredTts
import kotlinx.coroutines.delay
import java.util.concurrent.Executors

/** Risultato del coach: una riga per serie. */
class WorkoutOutcome(val sets: List<SetSummary>, val startedAt: Long, val endedAt: Long)

private enum class Stage { SETUP, ACTIVE, REST, DONE }

private val NUMBERS = listOf(
    "", "uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove", "dieci",
    "undici", "dodici", "tredici", "quattordici", "quindici", "sedici", "diciassette", "diciotto", "diciannove", "venti",
)

/**
 * Coach con fotocamera a schermo intero:
 * appoggi il telefono, ti metti in posizione, Alfred conta le ripetizioni a voce,
 * corregge la postura, gestisce serie e recupero e alla fine mostra il riepilogo.
 */
@Composable
fun WorkoutCoachDialog(
    spec: ExerciseSpec,
    target: Exercises.Target,
    title: String,
    onDismiss: () -> Unit,
    onFinish: (WorkoutOutcome) -> Unit,
) {
    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false),
    ) {
        val context = LocalContext.current
        var hasCamera by remember {
            mutableStateOf(ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED)
        }
        val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { hasCamera = it }
        LaunchedEffect(Unit) { if (!hasCamera) permission.launch(Manifest.permission.CAMERA) }

        Box(Modifier.fillMaxSize().background(Color.Black)) {
            if (hasCamera) CoachContent(spec, target, title, onDismiss, onFinish)
            else Column(Modifier.align(Alignment.Center).padding(32.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Text("Serve la fotocamera per il coach", color = Color.White)
                Spacer(Modifier.height(12.dp))
                Button(onClick = { permission.launch(Manifest.permission.CAMERA) },
                    colors = ButtonDefaults.buttonColors(containerColor = Orange)) { Text("Consenti") }
                OutlinedButton(onClick = onDismiss) { Text("Chiudi", color = Color.White) }
            }
        }
    }
}

@Composable
private fun CoachContent(
    spec: ExerciseSpec,
    target: Exercises.Target,
    title: String,
    onDismiss: () -> Unit,
    onFinish: (WorkoutOutcome) -> Unit,
) {
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    val main = remember { Handler(Looper.getMainLooper()) }
    val executor = remember { Executors.newSingleThreadExecutor() }
    val previewView = remember { PreviewView(context).apply { scaleType = PreviewView.ScaleType.FILL_CENTER } }

    var front by remember { mutableStateOf(true) }
    var muted by remember { mutableStateOf(false) }
    var trackerError by remember { mutableStateOf<String?>(null) }
    var pose by remember { mutableStateOf<PoseFrame?>(null) }

    var stage by remember { mutableStateOf(Stage.SETUP) }
    var setIndex by remember { mutableIntStateOf(0) }
    var counter by remember { mutableStateOf(RepCounter(spec)) }
    var frame by remember { mutableStateOf(CoachFrame(false, null, 0f, 0, 0, 0L, null)) }
    var restLeft by remember { mutableIntStateOf(0) }
    var visibleSince by remember { mutableLongStateOf(0L) }
    var lastCueAt by remember { mutableLongStateOf(0L) }
    val results = remember { mutableStateListOf<SetSummary>() }
    val startedAt = remember { System.currentTimeMillis() }

    val tts = remember { AlfredTts(context) {} }
    DisposableEffect(Unit) { onDispose { tts.shutdown() } }
    fun say(text: String, cue: Boolean = false) {
        if (muted) return
        val now = SystemClock.elapsedRealtime()
        if (cue && now - lastCueAt < CUE_INTERVAL_MS) return
        if (cue) lastCueAt = now
        tts.speak(text)
    }

    fun finishSet() {
        results += counter.summary()
        if (results.size >= target.sets) {
            stage = Stage.DONE
            say("Esercizio completato. Ottimo lavoro!")
        } else {
            stage = Stage.REST
            restLeft = target.restSec
            say("Serie finita. Recupera ${target.restSec} secondi.")
        }
    }

    // ---------- tracker: posa → contatore (sul main thread) ----------
    val tracker = remember {
        PoseTracker(context, onPose = { p -> main.post { pose = p } }, onError = { trackerError = it })
    }
    DisposableEffect(Unit) { onDispose { tracker.close() } }

    LaunchedEffect(pose, stage) {
        val p = pose
        val view = p?.let { choosePoseView(spec, it.world, it.visibility) }
        val ts = p?.timestampMs ?: SystemClock.uptimeMillis()
        when (stage) {
            Stage.SETUP -> {
                // parte quando ti vede bene per 1,5 s di fila
                val ok = view != null && spec.keyPoints(view.side).all { view.vis(it) >= RepCounter.MIN_VISIBILITY }
                if (!ok) visibleSince = 0L
                else if (visibleSince == 0L) visibleSince = ts
                else if (ts - visibleSince > 1500) {
                    counter = RepCounter(spec)
                    stage = Stage.ACTIVE
                    say(if (setIndex == 0) "Pronto. Via!" else "Serie ${setIndex + 1}. Via!")
                }
            }
            Stage.ACTIVE -> {
                val (f, events) = counter.feed(view, ts)
                frame = f
                for (e in events) when (e) {
                    is CoachEvent.Rep -> say(NUMBERS.getOrElse(e.count) { e.count.toString() })
                    is CoachEvent.Partial -> say(e.cue, cue = true)
                    is CoachEvent.Fault -> say(e.cue, cue = true)
                    is CoachEvent.HoldSecond -> if (target.holdSec != null && e.seconds > 0 &&
                        (target.holdSec - e.seconds) in listOf(10, 5)) say("${target.holdSec - e.seconds} secondi")
                }
                val done = if (spec.isHold) f.holdMs / 1000 >= (target.holdSec ?: 30)
                           else f.reps >= (target.reps ?: Int.MAX_VALUE)
                if (done) finishSet()
            }
            else -> Unit
        }
    }

    // ---------- recupero ----------
    LaunchedEffect(stage, setIndex) {
        if (stage != Stage.REST) return@LaunchedEffect
        while (restLeft > 0) {
            delay(1000)
            restLeft--
            if (restLeft == 3) say("Tre, due, uno")
        }
        setIndex++
        visibleSince = 0L
        stage = Stage.SETUP
    }

    // ---------- CameraX ----------
    DisposableEffect(front) {
        val future = ProcessCameraProvider.getInstance(context)
        future.addListener({
            val provider = future.get()
            val preview = Preview.Builder().build().also { it.setSurfaceProvider(previewView.surfaceProvider) }
            val analysis = ImageAnalysis.Builder()
                .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_RGBA_8888)
                .build()
            analysis.setAnalyzer(executor) { proxy ->
                val bmp = runCatching {
                    val src = proxy.toBitmap()
                    val m = Matrix().apply {
                        postRotate(proxy.imageInfo.rotationDegrees.toFloat())
                        if (front) postScale(-1f, 1f) // come l'anteprima della fotocamera frontale
                    }
                    Bitmap.createBitmap(src, 0, 0, src.width, src.height, m, true)
                }.getOrNull()
                proxy.close()
                if (bmp != null) tracker.process(bmp, SystemClock.uptimeMillis())
            }
            runCatching {
                provider.unbindAll()
                provider.bindToLifecycle(
                    lifecycleOwner,
                    if (front) CameraSelector.DEFAULT_FRONT_CAMERA else CameraSelector.DEFAULT_BACK_CAMERA,
                    preview, analysis,
                )
            }
        }, ContextCompat.getMainExecutor(context))
        onDispose { runCatching { future.get().unbindAll() } }
    }
    DisposableEffect(Unit) { onDispose { executor.shutdown() } }

    // ---------- UI ----------
    Box(Modifier.fillMaxSize()) {
        AndroidView({ previewView }, Modifier.fillMaxSize())
        if (stage != Stage.DONE) SkeletonOverlay(pose, faulty = frame.activeFault != null)

        // barra superiore
        Row(Modifier.fillMaxWidth().statusBarsPadding().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onDismiss) { Icon(Icons.Default.Close, "Chiudi", tint = Color.White) }
            Column(Modifier.weight(1f)) {
                Text(title, color = Color.White, fontWeight = FontWeight.SemiBold, maxLines = 1)
                Text(
                    "Serie ${(setIndex + 1).coerceAtMost(target.sets)}/${target.sets} · " +
                        (target.reps?.let { "$it ripetizioni" } ?: "${target.holdSec} s"),
                    color = Color.White.copy(alpha = 0.8f), style = MaterialTheme.typography.bodySmall,
                )
            }
            IconButton(onClick = { muted = !muted }) {
                Icon(if (muted) Icons.AutoMirrored.Outlined.VolumeOff else Icons.AutoMirrored.Outlined.VolumeUp, "Voce", tint = Color.White)
            }
            IconButton(onClick = { front = !front }) { Icon(Icons.Outlined.Cameraswitch, "Cambia fotocamera", tint = Color.White) }
        }

        when (stage) {
            Stage.SETUP -> CenterCard {
                if (trackerError != null) {
                    Text(trackerError!!, color = Danger, fontWeight = FontWeight.SemiBold)
                } else {
                    CircularProgressIndicator(color = Orange, modifier = Modifier.size(36.dp))
                    Spacer(Modifier.height(12.dp))
                    Text("Mettiti in posizione", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    Text(spec.viewHint, color = TextSecondary)
                    Text("Parto quando ti vedo per intero", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                }
            }

            Stage.ACTIVE -> ActiveHud(spec, target, frame, onEndSet = { finishSet() })

            Stage.REST -> CenterCard {
                Text("Recupero", style = MaterialTheme.typography.titleMedium, color = TextSecondary)
                Text("$restLeft", fontSize = 72.sp, fontWeight = FontWeight.Bold, color = OrangeDark)
                results.lastOrNull()?.let {
                    Text(
                        if (spec.isHold) "Serie ${results.size}: ${it.holdSec} s" else "Serie ${results.size}: ${it.reps} ripetizioni",
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
                Spacer(Modifier.height(8.dp))
                OutlinedButton(onClick = { restLeft = 0 }) { Text("Salta il recupero", color = Orange) }
            }

            Stage.DONE -> SummaryPanel(spec, target, results) {
                onFinish(WorkoutOutcome(results.toList(), startedAt, System.currentTimeMillis()))
            }
        }
    }
}

@Composable
private fun ActiveHud(spec: ExerciseSpec, target: Exercises.Target, f: CoachFrame, onEndSet: () -> Unit) {
    Box(Modifier.fillMaxSize()) {
        // contatore grande
        Column(
            Modifier.align(Alignment.TopEnd).padding(top = 96.dp, end = 16.dp)
                .background(Color.Black.copy(alpha = 0.55f), RoundedCornerShape(20.dp)).padding(16.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            if (spec.isHold) {
                Text("${f.holdMs / 1000}", fontSize = 64.sp, fontWeight = FontWeight.Bold, color = Color.White)
                Text("/ ${target.holdSec} s", color = Color.White.copy(alpha = 0.8f))
            } else {
                Text("${f.reps}", fontSize = 64.sp, fontWeight = FontWeight.Bold, color = Color.White)
                Text("/ ${target.reps}", color = Color.White.copy(alpha = 0.8f))
                if (f.partials > 0) Text("${f.partials} parziali", color = Orange, style = MaterialTheme.typography.labelSmall)
            }
        }

        Column(
            Modifier.align(Alignment.BottomCenter).fillMaxWidth().navigationBarsPadding().padding(16.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            // feedback di forma
            Surface(
                shape = RoundedCornerShape(50),
                color = when {
                    !f.visible -> Color.Black.copy(alpha = 0.6f)
                    f.activeFault != null -> Danger
                    else -> Online
                },
            ) {
                Text(
                    when {
                        !f.visible -> "Non ti vedo bene: ${spec.viewHint.lowercase()}"
                        f.activeFault != null -> f.activeFault.orEmpty()
                        else -> "Esecuzione corretta"
                    },
                    color = Color.White, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.padding(horizontal = 18.dp, vertical = 10.dp),
                )
            }
            Spacer(Modifier.height(12.dp))
            if (!spec.isHold) {
                // ampiezza del movimento verso il picco
                LinearProgressIndicator(
                    progress = { f.progress },
                    modifier = Modifier.fillMaxWidth(0.8f).height(10.dp),
                    color = if (f.progress >= 1f) Online else Orange,
                    trackColor = Color.White.copy(alpha = 0.3f),
                    strokeCap = StrokeCap.Round,
                )
                Spacer(Modifier.height(4.dp))
                Text("Ampiezza del movimento", color = Color.White.copy(alpha = 0.7f), style = MaterialTheme.typography.labelSmall)
                Spacer(Modifier.height(12.dp))
            }
            OutlinedButton(onClick = onEndSet) { Text("Fine serie", color = Color.White) }
        }
    }
}

@Composable
private fun SummaryPanel(spec: ExerciseSpec, target: Exercises.Target, results: List<SetSummary>, onSave: () -> Unit) {
    val cueByCode = spec.rules.associate { it.code to it.cue }
    Column(
        Modifier.fillMaxSize().background(Color.White).statusBarsPadding().navigationBarsPadding()
            .verticalScroll(rememberScrollState()).padding(20.dp),
    ) {
        Spacer(Modifier.height(40.dp))
        Text("Esercizio completato", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Text(spec.label, color = OrangeDark, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(16.dp))
        results.forEachIndexed { i, s ->
            Row(
                Modifier.fillMaxWidth().padding(vertical = 4.dp).background(OrangeSoft, RoundedCornerShape(12.dp)).padding(12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("Serie ${i + 1}", fontWeight = FontWeight.SemiBold, modifier = Modifier.width(72.dp))
                Column(Modifier.weight(1f)) {
                    Text(
                        if (spec.isHold) "${s.holdSec} s su ${target.holdSec} s"
                        else "${s.reps}/${target.reps} ripetizioni" + if (s.partials > 0) " · ${s.partials} parziali" else "",
                    )
                    s.avgRepSec?.let { Text("Ritmo: %.1f s per ripetizione".format(it), style = MaterialTheme.typography.bodySmall, color = TextSecondary) }
                }
            }
        }
        val faults = results.flatMap { it.faults.entries }.groupBy({ it.key }, { it.value }).mapValues { it.value.sum() }
        Spacer(Modifier.height(12.dp))
        Text("Postura", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
        if (faults.isEmpty()) Text("Nessun errore rilevato 👏", color = Online)
        faults.forEach { (code, n) ->
            Text("• ${cueByCode[code] ?: code}: $n ${if (spec.isHold) "volte" else "ripetizioni"}", color = TextSecondary)
        }
        Spacer(Modifier.height(24.dp))
        Button(
            onClick = onSave,
            colors = ButtonDefaults.buttonColors(containerColor = Orange),
            shape = RoundedCornerShape(14.dp),
            modifier = Modifier.fillMaxWidth().height(52.dp),
        ) { Text("Salva allenamento", fontWeight = FontWeight.SemiBold) }
        Text(
            "Le calorie bruciate le calcola il personal trainer sul server.",
            style = MaterialTheme.typography.bodySmall, color = TextSecondary, modifier = Modifier.padding(top = 8.dp),
        )
    }
}

@Composable
private fun CenterCard(content: @Composable () -> Unit) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Surface(shape = RoundedCornerShape(24.dp), color = Color.White, modifier = Modifier.padding(32.dp)) {
            Column(Modifier.padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(4.dp)) { content() }
        }
    }
}

/** Scheletro sopra l'anteprima (stessa trasformazione FILL_CENTER di PreviewView). */
@Composable
private fun SkeletonOverlay(pose: PoseFrame?, faulty: Boolean) {
    val p = pose ?: return
    Canvas(Modifier.fillMaxSize()) {
        val scale = maxOf(size.width / p.imageWidth, size.height / p.imageHeight)
        val dx = (size.width - p.imageWidth * scale) / 2
        val dy = (size.height - p.imageHeight * scale) / 2
        fun pt(i: Int) = Offset(p.image[i].x * p.imageWidth * scale + dx, p.image[i].y * p.imageHeight * scale + dy)
        val color = if (faulty) Danger else Orange
        Lm.BONES.forEach { (a, b) ->
            if (p.visibility[a] > 0.5f && p.visibility[b] > 0.5f) {
                drawLine(color, pt(a), pt(b), strokeWidth = 6.dp.toPx(), cap = StrokeCap.Round)
            }
        }
        (11..32).forEach { i ->
            if (p.visibility[i] > 0.5f) {
                drawCircle(Color.White, 6.dp.toPx(), pt(i))
                drawCircle(color, 4.dp.toPx(), pt(i))
            }
        }
    }
}

private const val CUE_INTERVAL_MS = 3500L

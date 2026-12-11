package com.alfred.app.ui.body

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.media.AudioManager
import android.media.ToneGenerator
import android.speech.tts.TextToSpeech
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Cameraswitch
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.ContextCompat
import com.alfred.app.ui.components.HoloCyan
import com.alfred.app.ui.food.FoodImages
import kotlinx.coroutines.delay
import java.io.ByteArrayOutputStream
import java.util.Collections
import java.util.Locale
import java.util.concurrent.Executors

/** Durata del giro e numero di fotogrammi: 30 JPEG da ~40 KB stanno comodi in un messaggio WebSocket. */
private const val TURN_MS = 20_000L
private const val FRAMES = 30
private const val COUNTDOWN_S = 10
private const val FRAME_SIDE = 640

/**
 * Scansione 3D: il telefono resta fermo (appoggiato o su un treppiede, a 2–3 m), la persona si mette in posa ad A e
 * gira lentamente su sé stessa per un giro completo in circa 20 secondi. La voce guida i tempi: non serve guardare
 * lo schermo. Ritorna i fotogrammi JPEG in base64.
 */
@Composable
fun BodyCapture(onDone: (List<String>) -> Unit, onDismiss: () -> Unit) {
    val context = LocalContext.current
    var hasCamera by remember {
        mutableStateOf(ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED)
    }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { hasCamera = it }
    LaunchedEffect(Unit) { if (!hasCamera) permission.launch(Manifest.permission.CAMERA) }

    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Box(Modifier.fillMaxSize().background(Color.Black)) {
            if (hasCamera) CaptureContent(onDone, onDismiss)
            else Column(Modifier.align(Alignment.Center).padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Text("Serve la fotocamera per la scansione 3D", color = Color.White)
                Button(onClick = { permission.launch(Manifest.permission.CAMERA) }) { Text("Consenti") }
            }
        }
    }
}

private enum class Phase { READY, COUNTDOWN, TURNING, DONE }

@Composable
private fun CaptureContent(onDone: (List<String>) -> Unit, onDismiss: () -> Unit) {
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    val previewView = remember { PreviewView(context).apply { scaleType = PreviewView.ScaleType.FIT_CENTER } }
    val executor = remember { Executors.newSingleThreadExecutor() }
    val frames = remember { Collections.synchronizedList(mutableListOf<String>()) }
    var phase by remember { mutableStateOf(Phase.READY) }
    var count by remember { mutableIntStateOf(COUNTDOWN_S) }
    var got by remember { mutableIntStateOf(0) }
    var front by remember { mutableStateOf(false) }
    // stato letto dal thread della fotocamera
    val capture = remember { java.util.concurrent.atomic.AtomicBoolean(false) }
    val lastFrame = remember { java.util.concurrent.atomic.AtomicLong(0) }

    // voce italiana e bip
    val tts = remember { arrayOfNulls<TextToSpeech>(1) }
    DisposableEffect(Unit) {
        tts[0] = TextToSpeech(context) { st -> if (st == TextToSpeech.SUCCESS) tts[0]?.language = Locale.ITALIAN }
        onDispose { tts[0]?.shutdown() }
    }
    val beep = remember { runCatching { ToneGenerator(AudioManager.STREAM_MUSIC, 80) }.getOrNull() }
    DisposableEffect(Unit) { onDispose { beep?.release() } }
    fun say(s: String) { tts[0]?.speak(s, TextToSpeech.QUEUE_FLUSH, null, s) }

    DisposableEffect(front) {
        val future = ProcessCameraProvider.getInstance(context)
        future.addListener({
            val provider = future.get()
            val preview = Preview.Builder().build().also { it.setSurfaceProvider(previewView.surfaceProvider) }
            val analysis = ImageAnalysis.Builder()
                .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_RGBA_8888)
                .build()
            analysis.setAnalyzer(executor) { proxy: ImageProxy ->
                val now = System.currentTimeMillis()
                if (capture.get() && now - lastFrame.get() >= TURN_MS / FRAMES && frames.size < FRAMES) {
                    lastFrame.set(now)
                    runCatching {
                        val bmp = FoodImages.scaled(proxy.toBitmap(), proxy.imageInfo.rotationDegrees, FRAME_SIDE)
                        frames.add(jpegB64(bmp))
                    }
                }
                proxy.close()
            }
            runCatching {
                provider.unbindAll()
                provider.bindToLifecycle(lifecycleOwner,
                    if (front) CameraSelector.DEFAULT_FRONT_CAMERA else CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis)
            }
        }, ContextCompat.getMainExecutor(context))
        onDispose { runCatching { future.get().unbindAll() } }
    }
    DisposableEffect(Unit) { onDispose { executor.shutdown() } }

    LaunchedEffect(phase) {
        when (phase) {
            Phase.COUNTDOWN -> {
                say("Appoggia il telefono e allontanati. Braccia un po' aperte. Inizio tra dieci secondi.")
                for (s in COUNTDOWN_S downTo 1) {
                    count = s
                    if (s <= 3) beep?.startTone(ToneGenerator.TONE_PROP_BEEP, 150)
                    delay(1000)
                }
                phase = Phase.TURNING
            }
            Phase.TURNING -> {
                frames.clear(); lastFrame.set(0)
                beep?.startTone(ToneGenerator.TONE_PROP_ACK, 300)
                say("Gira lentamente su te stesso, un giro completo.")
                capture.set(true)
                val t0 = System.currentTimeMillis()
                var half = false
                while (System.currentTimeMillis() - t0 < TURN_MS + 800 && frames.size < FRAMES) {
                    got = frames.size
                    if (!half && System.currentTimeMillis() - t0 > TURN_MS / 2) { half = true; say("Metà giro") }
                    delay(200)
                }
                capture.set(false)
                got = frames.size
                beep?.startTone(ToneGenerator.TONE_PROP_ACK, 400)
                say("Fatto. Torna al telefono.")
                phase = Phase.DONE
            }
            else -> Unit
        }
    }

    Box(Modifier.fillMaxSize()) {
        AndroidView({ previewView }, Modifier.fillMaxSize())
        SilhouetteGuide(Modifier.fillMaxSize(), active = phase == Phase.TURNING)
        Row(Modifier.fillMaxWidth().statusBarsPadding().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onDismiss) { Icon(Icons.Outlined.Close, "Chiudi", tint = Color.White) }
            Text("Scansione 3D", color = Color.White, style = MaterialTheme.typography.titleMedium,
                modifier = Modifier.weight(1f))
            IconButton(enabled = phase == Phase.READY || phase == Phase.DONE, onClick = { front = !front }) {
                Icon(Icons.Outlined.Cameraswitch, "Cambia fotocamera", tint = Color.White)
            }
        }
        Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().navigationBarsPadding()
            .background(Color.Black.copy(alpha = .55f)).padding(18.dp),
            horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) {
            when (phase) {
                Phase.READY -> {
                    Text("Telefono fermo all'altezza della vita, a 2–3 metri. Inquadrati intero, dalla testa ai piedi, " +
                        "con uno sfondo il più semplice possibile. Abiti aderenti, braccia leggermente aperte (posa ad A). " +
                        "Ti guido con la voce: un giro completo, lento, in circa 20 secondi.",
                        color = Color.White, textAlign = TextAlign.Center, style = MaterialTheme.typography.bodyMedium)
                    Button(onClick = { phase = Phase.COUNTDOWN }, colors = ButtonDefaults.buttonColors(containerColor = HoloCyan),
                        shape = RoundedCornerShape(14.dp), modifier = Modifier.fillMaxWidth().height(50.dp)) {
                        Text("Inizia", color = Color.Black, fontWeight = FontWeight.SemiBold)
                    }
                }
                Phase.COUNTDOWN -> Text("$count", color = HoloCyan, fontSize = 64.sp, fontWeight = FontWeight.Bold)
                Phase.TURNING -> {
                    CircularProgressIndicator(progress = { got / FRAMES.toFloat() }, color = HoloCyan,
                        modifier = Modifier.size(64.dp), strokeWidth = 5.dp)
                    Text("Gira lentamente… $got / $FRAMES", color = Color.White)
                }
                Phase.DONE -> {
                    Text(if (got >= 12) "Ripresa fatta: $got fotogrammi" else "Troppo pochi fotogrammi ($got): riprova",
                        color = Color.White)
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Button(onClick = { phase = Phase.READY }) { Text("Rifai") }
                        if (got >= 12) Button(onClick = { onDone(frames.toList()) },
                            colors = ButtonDefaults.buttonColors(containerColor = HoloCyan)) {
                            Text("Usa questa", color = Color.Black)
                        }
                    }
                }
            }
        }
    }
}

/** Sagoma guida in posa ad A: la persona deve stare tutta dentro. */
@Composable
private fun SilhouetteGuide(modifier: Modifier, active: Boolean) {
    Canvas(modifier) {
        val h = size.height * 0.72f
        val top = size.height * 0.12f
        val cx = size.width / 2
        val c = if (active) HoloCyan else Color.White.copy(alpha = .7f)
        val st = Stroke(width = 3.dp.toPx(), cap = StrokeCap.Round,
            pathEffect = if (active) null else PathEffect.dashPathEffect(floatArrayOf(18f, 12f)))
        fun p(x: Float, y: Float) = Offset(cx + x * h, top + y * h)
        drawCircle(c, radius = 0.06f * h, center = p(0f, 0.07f), style = st)
        val body = listOf(p(-0.02f, 0.13f), p(-0.13f, 0.19f), p(-0.24f, 0.52f), p(-0.20f, 0.53f), p(-0.10f, 0.28f),
            p(-0.10f, 0.52f), p(-0.11f, 1f), p(-0.03f, 1f), p(0f, 0.58f), p(0.03f, 1f), p(0.11f, 1f), p(0.10f, 0.52f),
            p(0.10f, 0.28f), p(0.20f, 0.53f), p(0.24f, 0.52f), p(0.13f, 0.19f), p(0.02f, 0.13f))
        for (i in 0 until body.size - 1) drawLine(c, body[i], body[i + 1], st.width, StrokeCap.Round, st.pathEffect)
    }
}

private fun jpegB64(bmp: Bitmap): String {
    val out = ByteArrayOutputStream()
    bmp.compress(Bitmap.CompressFormat.JPEG, 75, out)
    return android.util.Base64.encodeToString(out.toByteArray(), android.util.Base64.NO_WRAP)
}

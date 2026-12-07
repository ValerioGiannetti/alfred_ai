package com.alfred.app.ui.food

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Bitmap
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.annotation.OptIn
import androidx.camera.core.CameraSelector
import androidx.camera.core.ExperimentalGetImage
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.scaleIn
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.Canvas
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
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.outlined.AutoMode
import androidx.compose.material.icons.outlined.FlashOff
import androidx.compose.material.icons.outlined.FlashOn
import androidx.compose.material.icons.outlined.PhotoLibrary
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.alfred.app.net.DetectedLabel
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.google.mlkit.vision.common.InputImage
import kotlinx.coroutines.delay
import java.util.concurrent.Executors

/** Risultato dello scanner: foto JPEG pronta per il server + cibi riconosciuti sul telefono. */
class ScanCapture(val jpeg: ByteArray, val preview: Bitmap, val labels: List<DetectedLabel>)

private const val ANALYSIS_MS = 250L         // un frame ogni 250 ms
private const val FOOD_MODEL_MIN = 0.35f     // confidenza minima "c'è cibo" con il modello cibo (etichette ballerine)
private const val BASE_MODEL_MIN = 0.55f     // e con il modello base
private const val STEADY_MAX = 9f            // movimento medio (0-255) sotto cui il telefono è "fermo"
private const val LOCK_STEP = 0.2f           // +20% a frame buono → ~1,25 s per scattare
private const val LOCK_DECAY = 0.12f         // -12% a frame storto: un frame mosso non azzera tutto
private const val GRID = 16

/** Luminosità su una griglia 16×16 del frame (piano Y): serve a capire se il telefono si muove. */
private fun lumaGrid(proxy: ImageProxy): IntArray? = runCatching {
    val plane = proxy.planes[0]
    val buf = plane.buffer
    val out = IntArray(GRID * GRID)
    for (gy in 0 until GRID) for (gx in 0 until GRID) {
        val x = (2 * gx + 1) * proxy.width / (2 * GRID)
        val y = (2 * gy + 1) * proxy.height / (2 * GRID)
        out[gy * GRID + gx] = buf.get(y * plane.rowStride + x * plane.pixelStride).toInt() and 0xFF
    }
    out
}.getOrNull()

private fun motion(a: IntArray?, b: IntArray?): Float {
    if (a == null || b == null) return Float.MAX_VALUE
    var sum = 0
    for (i in a.indices) sum += kotlin.math.abs(a[i] - b[i])
    return sum.toFloat() / a.size
}

/**
 * Scanner del cibo a schermo intero (stile scanner di codici):
 *  - anteprima live con mirino animato: respira mentre cerca, si stringe e diventa arancione quando vede cibo,
 *    onde dal centro mentre aggancia, flash e vibrazione allo scatto;
 *  - ogni ~250 ms un frame va a ML Kit (cosa c'è) e si misura quanto si muove l'immagine (telefono fermo?);
 *  - "aggancio": sale finché c'è cibo e il telefono è fermo, scende piano se no (niente azzeramenti per un
 *    frame storto); al 100% scatta da solo (disattivabile), oppure premi il pulsante o scegli dalla galleria.
 */
@Composable
fun FoodScannerDialog(onDismiss: () -> Unit, onCaptured: (ScanCapture) -> Unit) {
    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false),
    ) {
        val context = LocalContext.current
        var hasCamera by remember {
            mutableStateOf(
                ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
            )
        }
        val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { hasCamera = it }
        LaunchedEffect(Unit) { if (!hasCamera) permission.launch(Manifest.permission.CAMERA) }

        Box(Modifier.fillMaxSize().background(Color.Black)) {
            if (hasCamera) {
                ScannerContent(onDismiss, onCaptured)
            } else {
                Column(
                    Modifier.align(Alignment.Center).padding(32.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Text("Serve la fotocamera per scansionare il cibo", color = Color.White)
                    Spacer(Modifier.height(12.dp))
                    Button(
                        onClick = { permission.launch(Manifest.permission.CAMERA) },
                        colors = ButtonDefaults.buttonColors(containerColor = Orange),
                    ) { Text("Consenti") }
                    Button(onClick = onDismiss, colors = ButtonDefaults.buttonColors(containerColor = Color.Transparent)) {
                        Text("Chiudi", color = Color.White)
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalGetImage::class)
@Composable
private fun ScannerContent(onDismiss: () -> Unit, onCaptured: (ScanCapture) -> Unit) {
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    val haptic = LocalHapticFeedback.current
    val labeler = remember { FoodLabeler(context) }
    val foodMin = if (labeler.usesFoodModel) FOOD_MODEL_MIN else BASE_MODEL_MIN
    val analysisExecutor = remember { Executors.newSingleThreadExecutor() }
    val imageCapture = remember {
        ImageCapture.Builder().setCaptureMode(ImageCapture.CAPTURE_MODE_MINIMIZE_LATENCY).build()
    }
    val previewView = remember { PreviewView(context).apply { scaleType = PreviewView.ScaleType.FILL_CENTER } }

    var labels by remember { mutableStateOf<List<DetectedLabel>>(emptyList()) }
    var foodSeen by remember { mutableStateOf(false) }
    var steady by remember { mutableStateOf(false) }
    var lock by remember { mutableFloatStateOf(0f) }
    var autoCapture by remember { mutableStateOf(true) }
    var torch by remember { mutableStateOf(false) }
    var capturing by remember { mutableStateOf(false) }
    var shots by remember { mutableIntStateOf(0) }      // ogni scatto fa partire il flash
    var cameraControl by remember { mutableStateOf<androidx.camera.core.CameraControl?>(null) }
    val currentLabels by rememberUpdatedState(labels)
    val captured by rememberUpdatedState(onCaptured)
    val isCapturing by rememberUpdatedState(capturing)

    // ---------- avvio CameraX: preview + analisi + scatto ----------
    DisposableEffect(Unit) {
        val providerFuture = ProcessCameraProvider.getInstance(context)
        var lastAnalysis = 0L
        var lastGrid: IntArray? = null
        providerFuture.addListener({
            val provider = providerFuture.get()
            val preview = Preview.Builder().build().also { it.setSurfaceProvider(previewView.surfaceProvider) }
            val analysis = ImageAnalysis.Builder()
                .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                .build()
            analysis.setAnalyzer(analysisExecutor) { proxy: ImageProxy ->
                val now = System.currentTimeMillis()
                val media = proxy.image
                if (media == null || now - lastAnalysis < ANALYSIS_MS || isCapturing) { proxy.close(); return@setAnalyzer }
                lastAnalysis = now
                val grid = lumaGrid(proxy)
                val moved = motion(grid, lastGrid)
                lastGrid = grid
                val input = InputImage.fromMediaImage(media, proxy.imageInfo.rotationDegrees)
                labeler.process(input, onDone = { found ->   // sul thread principale
                    labels = found
                    foodSeen = (found.firstOrNull()?.confidence ?: 0f) >= foodMin
                    steady = moved <= STEADY_MAX
                    lock = if (foodSeen && steady) (lock + LOCK_STEP).coerceAtMost(1f)
                    else (lock - LOCK_DECAY).coerceAtLeast(0f)
                }, onComplete = { proxy.close() })
            }
            runCatching {
                provider.unbindAll()
                val camera = provider.bindToLifecycle(
                    lifecycleOwner, CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis, imageCapture,
                )
                cameraControl = camera.cameraControl
            }
        }, ContextCompat.getMainExecutor(context))

        onDispose {
            runCatching { providerFuture.get().unbindAll() }
            analysisExecutor.shutdown()
            labeler.close()
        }
    }

    LaunchedEffect(torch, cameraControl) { cameraControl?.enableTorch(torch) }

    fun takePhoto() {
        if (capturing) return
        capturing = true
        shots++
        haptic.performHapticFeedback(HapticFeedbackType.LongPress)
        imageCapture.takePicture(analysisExecutor, object : ImageCapture.OnImageCapturedCallback() {
            override fun onCaptureSuccess(image: ImageProxy) {
                val bmp = runCatching { FoodImages.scaled(image.toBitmap(), image.imageInfo.rotationDegrees) }.getOrNull()
                image.close()
                ContextCompat.getMainExecutor(context).execute {
                    if (bmp == null) { capturing = false; lock = 0f; return@execute }
                    captured(ScanCapture(FoodImages.jpeg(bmp), bmp, currentLabels))
                }
            }

            override fun onError(exception: ImageCaptureException) {
                ContextCompat.getMainExecutor(context).execute { capturing = false; lock = 0f }
            }
        })
    }

    // ---------- scatto automatico: aggancio al 100% ----------
    val ready = lock >= 1f
    LaunchedEffect(ready, autoCapture) { if (ready && autoCapture) takePhoto() }
    // piccolo "tic" quando compare il cibo
    LaunchedEffect(foodSeen) { if (foodSeen) haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove) }
    val ring by animateFloatAsState(lock, tween(ANALYSIS_MS.toInt(), easing = androidx.compose.animation.core.LinearEasing), label = "ring")

    // flash bianco allo scatto
    val flash = remember { androidx.compose.animation.core.Animatable(0f) }
    LaunchedEffect(shots) {
        if (shots == 0) return@LaunchedEffect
        flash.snapTo(0.85f)
        flash.animateTo(0f, tween(450))
    }

    // ---------- galleria ----------
    val gallery = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        val bmp = FoodImages.fromUri(context, uri) ?: return@rememberLauncherForActivityResult
        capturing = true
        labeler.process(InputImage.fromBitmap(bmp, 0), onDone = { found ->
            captured(ScanCapture(FoodImages.jpeg(bmp), bmp, found))
        }, onComplete = { capturing = false })
    }

    // ---------- UI ----------
    Box(Modifier.fillMaxSize()) {
        AndroidView({ previewView }, Modifier.fillMaxSize())
        ScannerOverlay(foodSeen = foodSeen, lock = ring)

        // barra superiore
        Row(
            Modifier.fillMaxWidth().statusBarsPadding().padding(8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = onDismiss) { Icon(Icons.Default.Close, "Chiudi", tint = Color.White) }
            Text(
                "Scanner cibo",
                color = Color.White, style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f),
            )
            IconButton(onClick = { torch = !torch }) {
                Icon(if (torch) Icons.Outlined.FlashOn else Icons.Outlined.FlashOff, "Flash", tint = Color.White)
            }
            IconButton(onClick = { autoCapture = !autoCapture }) {
                Icon(Icons.Outlined.AutoMode, "Scatto automatico", tint = if (autoCapture) Orange else Color.White)
            }
        }

        // etichette live sopra il mirino: entrano dal basso, il cambio di piatto scorre
        Column(
            Modifier.align(Alignment.TopCenter).padding(top = 110.dp).fillMaxWidth(),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            val top = labels.firstOrNull()
            val chipColor by animateColorAsState(if (foodSeen) Orange else Color.Black.copy(alpha = 0.6f), label = "chip")
            val chipScale by animateFloatAsState(if (foodSeen) 1.08f else 1f,
                spring(dampingRatio = Spring.DampingRatioMediumBouncy), label = "chipScale")
            AnimatedVisibility(visible = top != null, enter = fadeIn() + scaleIn(initialScale = 0.7f), exit = fadeOut()) {
                Surface(shape = RoundedCornerShape(50), color = chipColor, modifier = Modifier.scale(chipScale)) {
                    AnimatedContent(
                        targetState = top?.name ?: "",
                        transitionSpec = {
                            (slideInVertically { it } + fadeIn()) togetherWith (slideOutVertically { -it } + fadeOut())
                        },
                        label = "piatto",
                    ) { name ->
                        Text(
                            name, color = Color.White, fontWeight = FontWeight.SemiBold,
                            modifier = Modifier.padding(horizontal = 18.dp, vertical = 8.dp),
                        )
                    }
                }
            }
            Spacer(Modifier.height(6.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                labels.drop(1).take(3).forEach {
                    Surface(shape = RoundedCornerShape(50), color = Color.Black.copy(alpha = 0.45f)) {
                        Text(
                            it.name, color = Color.White, style = MaterialTheme.typography.labelSmall,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                        )
                    }
                }
            }
        }

        // barra inferiore
        Column(
            Modifier.align(Alignment.BottomCenter).fillMaxWidth()
                .background(Brush.verticalGradient(listOf(Color.Transparent, Color.Black.copy(alpha = 0.75f))))
                .navigationBarsPadding().padding(bottom = 24.dp, top = 40.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            val hint = when {
                capturing -> "Scatto…"
                ready && !autoCapture -> "Pronto: premi per scattare"
                foodSeen && !steady -> "Tieni fermo il telefono…"
                foodSeen && autoCapture -> "Ci siamo, non muoverti…"
                foodSeen -> "Cibo riconosciuto"
                labels.isEmpty() -> "Inquadra il piatto dall'alto"
                else -> "Avvicinati un po'"
            }
            AnimatedContent(targetState = hint, transitionSpec = { fadeIn() togetherWith fadeOut() }, label = "hint") {
                Text(it, color = Color.White, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
            }
            if (!labeler.usesFoodModel) Text(
                "Modello cibo non installato: riconoscimento base",
                color = Color.White.copy(alpha = 0.6f), style = MaterialTheme.typography.labelSmall,
            )
            Spacer(Modifier.height(16.dp))
            Row(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceEvenly,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(
                    onClick = { gallery.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) },
                    modifier = Modifier.size(52.dp).clip(CircleShape).background(Color.White.copy(alpha = 0.15f)),
                ) { Icon(Icons.Outlined.PhotoLibrary, "Galleria", tint = Color.White) }

                // pulsante di scatto: l'anello è l'aggancio, il pulsante pulsa quando è pronto
                val pulse = rememberInfiniteTransition(label = "shutter")
                val beat by pulse.animateFloat(1f, 1.07f, infiniteRepeatable(tween(420), RepeatMode.Reverse), label = "beat")
                val shutterColor by animateColorAsState(if (foodSeen) Orange else Color.White, label = "shutterColor")
                Box(contentAlignment = Alignment.Center, modifier = Modifier.size(88.dp)) {
                    CircularProgressIndicator(
                        progress = { ring },
                        modifier = Modifier.size(88.dp),
                        color = Orange, trackColor = Color.White.copy(alpha = 0.35f), strokeWidth = 5.dp,
                        strokeCap = StrokeCap.Round,
                    )
                    Box(
                        Modifier.size(68.dp).scale(if (foodSeen && !capturing) beat else 1f).clip(CircleShape)
                            .background(shutterColor)
                            .clickable(enabled = !capturing) { takePhoto() },
                        contentAlignment = Alignment.Center,
                    ) {
                        if (capturing) CircularProgressIndicator(color = OrangeDark, modifier = Modifier.size(28.dp))
                    }
                }
                Spacer(Modifier.width(52.dp))
            }
        }

        // flash dello scatto
        if (flash.value > 0f) Box(Modifier.fillMaxSize().background(Color.White.copy(alpha = flash.value)))
    }
}

/**
 * Mirino animato.
 *  - Cerca: fuori dal mirino è scuro, gli angoli "respirano" e una linea luminosa con scia scorre su e giù.
 *  - Vede cibo: il mirino si stringe con un rimbalzo, diventa arancione e dal centro partono delle onde.
 *  - Aggancio: gli angoli si allungano fino a chiudere il bordo man mano che l'aggancio sale.
 */
@Composable
private fun ScannerOverlay(foodSeen: Boolean, lock: Float) {
    val t = rememberInfiniteTransition(label = "scan")
    val y by t.animateFloat(0f, 1f, infiniteRepeatable(tween(1600), RepeatMode.Reverse), label = "y")
    val breath by t.animateFloat(1f, 1.035f, infiniteRepeatable(tween(1100), RepeatMode.Reverse), label = "breath")
    val wave by t.animateFloat(0f, 1f, infiniteRepeatable(tween(1400)), label = "wave")
    val squeeze by animateFloatAsState(if (foodSeen) 0.92f else 1f,
        spring(dampingRatio = Spring.DampingRatioMediumBouncy, stiffness = Spring.StiffnessLow), label = "squeeze")
    val color by animateColorAsState(if (foodSeen) Orange else Color.White, tween(250), label = "color")
    val scrim by animateFloatAsState(if (foodSeen) 0.55f else 0.4f, label = "scrim")

    Canvas(
        Modifier.fillMaxSize().graphicsLayer { compositingStrategy = CompositingStrategy.Offscreen }
    ) {
        val side = size.width * 0.8f * squeeze * (if (foodSeen) 1f else breath)
        val left = (size.width - side) / 2
        val top = (size.height - side) / 2
        val radius = CornerRadius(28.dp.toPx())
        val center = Offset(size.width / 2, size.height / 2)

        // fuori dal mirino più scuro (il "buco" fa risaltare il piatto)
        drawRect(Color.Black.copy(alpha = scrim))
        drawRoundRect(Color.Transparent, Offset(left, top), Size(side, side), radius, blendMode = BlendMode.Clear)

        if (foodSeen) {
            // onde che partono dal centro, due sfasate
            listOf(wave, (wave + 0.5f) % 1f).forEach { w ->
                drawCircle(Orange.copy(alpha = (1f - w) * 0.45f), radius = side * 0.12f + side * 0.38f * w, center = center,
                    style = Stroke(width = 3.dp.toPx()))
            }
        } else {
            // linea di scansione con scia
            val ly = top + side * y
            val trail = 70.dp.toPx()
            drawRect(
                Brush.verticalGradient(listOf(Color.Transparent, Orange.copy(alpha = 0.28f)), startY = ly - trail, endY = ly),
                Offset(left + 8.dp.toPx(), ly - trail), Size(side - 16.dp.toPx(), trail),
            )
            drawLine(
                Brush.horizontalGradient(listOf(Color.Transparent, Orange, Color.Transparent), startX = left, endX = left + side),
                Offset(left + 8.dp.toPx(), ly), Offset(left + side - 8.dp.toPx(), ly), 3.dp.toPx(), StrokeCap.Round,
            )
        }

        // angoli: si allungano con l'aggancio fino a chiudere il bordo
        val c = 34.dp.toPx() + (side / 2 - 34.dp.toPx()) * lock.coerceIn(0f, 1f)
        val sw = 5.dp.toPx()
        listOf(
            Offset(left, top) to Pair(1f, 1f), Offset(left + side, top) to Pair(-1f, 1f),
            Offset(left, top + side) to Pair(1f, -1f), Offset(left + side, top + side) to Pair(-1f, -1f),
        ).forEach { (o, d) ->
            drawLine(color, o, Offset(o.x + c * d.first, o.y), sw, StrokeCap.Round)
            drawLine(color, o, Offset(o.x, o.y + c * d.second), sw, StrokeCap.Round)
        }
    }
}

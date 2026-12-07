package com.alfred.app.ui.pantry

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.annotation.OptIn
import androidx.camera.core.CameraSelector
import androidx.camera.core.ExperimentalGetImage
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.outlined.FlashOff
import androidx.compose.material.icons.outlined.FlashOn
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.ContextCompat
import com.alfred.app.pantry.ExpiryParser
import com.alfred.app.ui.theme.Orange
import com.google.mlkit.vision.barcode.BarcodeScannerOptions
import com.google.mlkit.vision.barcode.BarcodeScanning
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import java.time.LocalDate
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

enum class ScanMode { BARCODE, EXPIRY }

/**
 * Fotocamera a schermo intero, tutto sul telefono (ML Kit):
 *  - BARCODE: EAN/UPC dei prodotti; per i codici 2D GS1 (DataMatrix, QR Digital Link) legge anche la scadenza.
 *  - EXPIRY: legge la data stampata ("da consumarsi entro…", "TMC…") e la propone quando la vede 2 volte uguale.
 */
@Composable
fun PantryScanner(
    mode: ScanMode,
    onBarcode: (code: String, expiry: LocalDate?) -> Unit = { _, _ -> },
    onExpiry: (date: LocalDate, monthOnly: Boolean) -> Unit = { _, _ -> },
    onManual: () -> Unit,
    onClose: () -> Unit,
) {
    val context = LocalContext.current
    var granted by remember {
        mutableStateOf(ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED)
    }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted = it }
    LaunchedEffect(Unit) { if (!granted) launcher.launch(Manifest.permission.CAMERA) }

    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Box(Modifier.fillMaxSize().background(Color.Black)) {
            if (granted) CameraAnalyzer(mode, onBarcode, onExpiry)
            else Text("Serve il permesso della fotocamera", color = Color.White, modifier = Modifier.align(Alignment.Center))

            // mirino
            Box(
                Modifier.align(Alignment.Center).fillMaxWidth(0.8f)
                    .height(if (mode == ScanMode.BARCODE) 180.dp else 120.dp)
                    .border(3.dp, Orange, RoundedCornerShape(16.dp)),
            )
            Column(Modifier.fillMaxWidth().statusBarsPadding().padding(8.dp)) {
                IconButton(onClick = onClose) { Icon(Icons.Filled.Close, "Chiudi", tint = Color.White) }
            }
            Surface(
                color = Color.Black.copy(alpha = 0.6f),
                modifier = Modifier.align(Alignment.BottomCenter).fillMaxWidth(),
            ) {
                Column(
                    Modifier.navigationBarsPadding().padding(20.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        if (mode == ScanMode.BARCODE) "Inquadra il codice a barre" else "Inquadra la data di scadenza",
                        color = Color.White, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                    )
                    Text(
                        if (mode == ScanMode.BARCODE) "Se c'è un codice QR o DataMatrix sulla confezione, prova anche quello: a volte contiene la scadenza."
                        else "\"Da consumarsi entro…\" o \"Da consumarsi preferibilmente entro…\". Avvicinati e tieni fermo il telefono.",
                        color = Color.White.copy(alpha = 0.8f), style = MaterialTheme.typography.bodySmall,
                        textAlign = TextAlign.Center,
                    )
                    TextButton(onClick = onManual) {
                        Text(if (mode == ScanMode.BARCODE) "Inserisci a mano" else "Scegli la data a mano", color = Orange)
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalGetImage::class)
@Composable
private fun CameraAnalyzer(
    mode: ScanMode,
    onBarcode: (String, LocalDate?) -> Unit,
    onExpiry: (LocalDate, Boolean) -> Unit,
) {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val barcodeCb by rememberUpdatedState(onBarcode)
    val expiryCb by rememberUpdatedState(onExpiry)
    val done = remember { AtomicBoolean(false) }
    var torch by remember { mutableStateOf(false) }
    var camera by remember { mutableStateOf<androidx.camera.core.Camera?>(null) }
    val executor = remember { Executors.newSingleThreadExecutor() }
    val main = remember { ContextCompat.getMainExecutor(context) }

    val barcodeScanner = remember {
        BarcodeScanning.getClient(
            BarcodeScannerOptions.Builder().setBarcodeFormats(
                Barcode.FORMAT_EAN_13, Barcode.FORMAT_EAN_8, Barcode.FORMAT_UPC_A, Barcode.FORMAT_UPC_E,
                Barcode.FORMAT_DATA_MATRIX, Barcode.FORMAT_QR_CODE,
            ).build(),
        )
    }
    val textRecognizer = remember { TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS) }
    var lastDate by remember { mutableStateOf<LocalDate?>(null) }

    DisposableEffect(Unit) {
        onDispose {
            executor.shutdown()
            barcodeScanner.close()
            textRecognizer.close()
        }
    }

    Box(Modifier.fillMaxSize()) {
        AndroidView(
            modifier = Modifier.fillMaxSize(),
            factory = { ctx ->
                val view = PreviewView(ctx)
                val providerFuture = ProcessCameraProvider.getInstance(ctx)
                providerFuture.addListener({
                    val provider = providerFuture.get()
                    val preview = Preview.Builder().build().also { it.setSurfaceProvider(view.surfaceProvider) }
                    val analysis = ImageAnalysis.Builder()
                        .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).build()
                    analysis.setAnalyzer(executor) { proxy ->
                        val media = proxy.image
                        if (media == null || done.get()) { proxy.close(); return@setAnalyzer }
                        val image = InputImage.fromMediaImage(media, proxy.imageInfo.rotationDegrees)
                        if (mode == ScanMode.BARCODE) {
                            barcodeScanner.process(image)
                                .addOnSuccessListener(main) { codes ->
                                    for (b in codes) {
                                        val raw = b.rawValue ?: continue
                                        val result = when (b.format) {
                                            Barcode.FORMAT_DATA_MATRIX, Barcode.FORMAT_QR_CODE ->
                                                ExpiryParser.fromGs1(raw)?.let { g -> g.gtin?.let { it to g.expiry } }
                                            else -> raw.filter(Char::isDigit).takeIf { it.length >= 8 }?.let { it to null }
                                        } ?: continue
                                        if (done.compareAndSet(false, true)) barcodeCb(result.first, result.second)
                                        break
                                    }
                                }
                                .addOnCompleteListener { proxy.close() }
                        } else {
                            textRecognizer.process(image)
                                .addOnSuccessListener(main) { text ->
                                    val found = ExpiryParser.fromText(text.text) ?: return@addOnSuccessListener
                                    // conferma: la stessa data letta in due fotogrammi di fila
                                    if (found.date == lastDate && done.compareAndSet(false, true)) {
                                        expiryCb(found.date, found.monthOnly)
                                    }
                                    lastDate = found.date
                                }
                                .addOnCompleteListener { proxy.close() }
                        }
                    }
                    runCatching {
                        provider.unbindAll()
                        camera = provider.bindToLifecycle(owner, CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis)
                    }
                }, main)
                view
            },
        )
        IconButton(
            onClick = { torch = !torch; camera?.cameraControl?.enableTorch(torch) },
            modifier = Modifier.align(Alignment.TopEnd).statusBarsPadding().padding(8.dp)
                .size(48.dp).background(Color.Black.copy(alpha = 0.4f), RoundedCornerShape(24.dp)),
        ) { Icon(if (torch) Icons.Outlined.FlashOn else Icons.Outlined.FlashOff, "Torcia", tint = Color.White) }
        Spacer(Modifier.height(1.dp))
    }
}

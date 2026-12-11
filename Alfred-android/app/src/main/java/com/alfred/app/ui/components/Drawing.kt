package com.alfred.app.ui.components

import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.drawable.BitmapDrawable
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material.icons.outlined.ViewInAr
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.FileProvider
import coil.ImageLoader
import coil.compose.AsyncImage
import coil.decode.SvgDecoder
import coil.request.ImageRequest
import coil.request.SuccessResult
import com.alfred.app.net.ProjectDrawing
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.TextSecondary
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

/**
 * Disegni dell'Officina: il server li manda come SVG. Coil + AndroidSVG li disegnano; il file sta nella cache
 * (un file per versione del disegno) così Coil lo legge come un'immagine normale.
 */
private fun svgFile(context: Context, d: ProjectDrawing): File {
    val dir = File(context.cacheDir, "disegni").apply { mkdirs() }
    val f = File(dir, "${d.id}-${d.updated}.svg")
    if (!f.exists()) {
        dir.listFiles { x -> x.name.startsWith("${d.id}-") }?.forEach { it.delete() }   // versioni vecchie
        f.writeText(d.svg)
    }
    return f
}

@Composable
private fun rememberSvgFile(d: ProjectDrawing): File? {
    val context = LocalContext.current
    val file by produceState<File?>(null, d.id, d.updated) {
        value = withContext(Dispatchers.IO) { runCatching { svgFile(context, d) }.getOrNull() }
    }
    return file
}

private fun request(context: Context, file: File, sizePx: Int) = ImageRequest.Builder(context)
    .data(file)
    .decoderFactory(SvgDecoder.Factory())
    .size(sizePx)
    .crossfade(true)
    .build()

/** Anteprima del disegno (miniatura nella scheda del progetto). */
@Composable
fun DrawingThumbnail(d: ProjectDrawing, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val file = rememberSvgFile(d)
    Box(modifier.background(Color.White), contentAlignment = Alignment.Center) {
        if (file == null) CircularProgressIndicator(color = Orange, strokeWidth = 2.dp)
        else AsyncImage(
            model = request(context, file, 900),
            contentDescription = d.title,
            contentScale = ContentScale.Fit,
            modifier = Modifier.fillMaxSize(),
        )
    }
}

/** Disegno a tutto schermo: pizzica per ingrandire, trascina per spostarti, doppio tocco per tornare intero. */
@Composable
fun DrawingViewer(d: ProjectDrawing, onClose: () -> Unit, onDelete: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val file = rememberSvgFile(d)
    var scale by remember { mutableFloatStateOf(1f) }
    var offset by remember { mutableStateOf(Offset.Zero) }
    var confirm by remember { mutableStateOf(false) }
    var holo by remember { mutableStateOf(false) }

    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Box(Modifier.fillMaxSize().background(if (holo) HoloDark else Color.White)) {
            if (file == null) CircularProgressIndicator(Modifier.align(Alignment.Center), color = Orange)
            else if (holo) androidx.compose.ui.viewinterop.AndroidView(
                modifier = Modifier.fillMaxSize().statusBarsPadding().padding(top = 48.dp),
                factory = { ctx ->
                    viewerWebView(ctx, file.parentFile!!, "holo2d.html?src=/modelli/${file.name}" +
                        "&title=${android.net.Uri.encode(d.title)}&kind=${d.kind}", HoloDark) {}
                },
                onRelease = { it.destroy() },
            )
            else AsyncImage(
                // più grande dello schermo: resta nitido quando ingrandisci
                model = request(context, file, 3000),
                contentDescription = d.title,
                contentScale = ContentScale.Fit,
                modifier = Modifier
                    .fillMaxSize()
                    .pointerInput(d.id) {
                        detectTransformGestures { _, pan, zoom, _ ->
                            scale = (scale * zoom).coerceIn(1f, 8f)
                            offset = if (scale == 1f) Offset.Zero else offset + pan
                        }
                    }
                    .pointerInput(d.id) {
                        detectTapGestures(onDoubleTap = { scale = if (scale > 1f) 1f else 2.5f; offset = Offset.Zero })
                    }
                    .graphicsLayer(scaleX = scale, scaleY = scale, translationX = offset.x, translationY = offset.y),
            )
            Row(
                Modifier.fillMaxWidth().background(Color.White.copy(alpha = 0.92f)).statusBarsPadding()
                    .padding(horizontal = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = onClose) { Icon(Icons.Outlined.Close, "Chiudi") }
                Text(d.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.weight(1f))
                IconButton(enabled = file != null, onClick = { holo = !holo }) {
                    Icon(Icons.Outlined.ViewInAr, "Ologramma",
                        tint = if (holo) HoloCyan else TextSecondary)
                }
                IconButton(enabled = file != null, onClick = {
                    file?.let { f -> scope.launch { share(context, d, f) } }
                }) { Icon(Icons.Outlined.Share, "Condividi come immagine") }
                IconButton(onClick = { confirm = true }) { Icon(Icons.Outlined.DeleteOutline, "Elimina", tint = Danger) }
            }
            if (!holo) Text(
                d.file?.let { "Sul server: $it · pizzica per ingrandire" } ?: "Pizzica per ingrandire",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                modifier = Modifier.align(Alignment.BottomCenter).padding(12.dp),
            )
        }
    }
    if (confirm) AlertDialog(
        onDismissRequest = { confirm = false },
        title = { Text("Eliminare il disegno «${d.title}»?") },
        text = { Text("Puoi sempre chiedere all'Officina di rifarlo.") },
        confirmButton = { TextButton(onClick = { confirm = false; onDelete() }) { Text("Elimina", color = Danger) } },
        dismissButton = { TextButton(onClick = { confirm = false }) { Text("Annulla") } },
    )
}

/** Condivide il disegno come PNG (WhatsApp, email, Drive leggono le immagini, non sempre gli SVG). */
private suspend fun share(context: Context, d: ProjectDrawing, svg: File) {
    val png = withContext(Dispatchers.IO) {
        val result = ImageLoader(context).execute(
            ImageRequest.Builder(context).data(svg).decoderFactory(SvgDecoder.Factory()).size(2400)
                .allowHardware(false).build()
        )
        val bmp = ((result as? SuccessResult)?.drawable as? BitmapDrawable)?.bitmap ?: return@withContext null
        val dir = File(context.cacheDir, "condivisi").apply { mkdirs() }
        val name = d.title.replace(Regex("[^A-Za-z0-9àèéìòù _-]"), "").trim().ifEmpty { "disegno" }
        File(dir, "$name.png").also { f -> f.outputStream().use { bmp.compress(Bitmap.CompressFormat.PNG, 100, it) } }
    } ?: return
    val uri = FileProvider.getUriForFile(context, "${context.packageName}.files", png)
    val send = Intent(Intent.ACTION_SEND).apply {
        type = "image/png"
        putExtra(Intent.EXTRA_STREAM, uri)
        putExtra(Intent.EXTRA_SUBJECT, d.title)
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }
    context.startActivity(Intent.createChooser(send, "Condividi il disegno").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
}

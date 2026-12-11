package com.alfred.app.ui.components

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.alfred.app.net.CadProgress
import kotlin.math.cos
import kotlin.math.sin

/**
 * Card in chat mentre l'Officina costruisce un modello 3D: un piccolo ologramma "in costruzione" (struttura a fil di
 * ferro che si compone strato per strato, anelli che ruotano), poi "Guarda l'ologramma" quando il modello è pronto.
 */
@Composable
fun CadBuildCard(c: CadProgress, onOpen: (() -> Unit)?, onDismiss: () -> Unit, modifier: Modifier = Modifier) {
    val t = rememberInfiniteTransition(label = "costruzione")
    val spin by t.animateFloat(0f, 360f, infiniteRepeatable(tween(6000, easing = LinearEasing)), label = "giro")
    val layer by t.animateFloat(0f, 1f, infiniteRepeatable(tween(2400, easing = LinearEasing), RepeatMode.Restart),
        label = "strato")
    val color = when (c.stage) { "failed" -> Color(0xFFFF7A6B); "done" -> Color(0xFF7DFFCF); else -> HoloCyan }
    Surface(color = HoloDark, shape = RoundedCornerShape(16.dp), modifier = modifier.fillMaxWidth()) {
        Row(Modifier.padding(start = 12.dp, top = 10.dp, bottom = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            Canvas(Modifier.size(64.dp)) {
                val cx = size.width / 2; val cy = size.height * 0.62f; val r = size.width * 0.42f
                val st = Stroke(1.5.dp.toPx())
                // anelli tratteggiati alla base
                drawOval(color.copy(alpha = .7f), Offset(cx - r, cy - r * 0.3f),
                    androidx.compose.ui.geometry.Size(r * 2, r * 0.6f),
                    style = Stroke(1.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(6f, 5f), spin / 4)))
                // cubo a fil di ferro che ruota, costruito fino allo strato corrente
                val a = Math.toRadians(spin.toDouble())
                val s = r * 0.55f
                val h = s * 1.3f
                val filled = if (c.stage == "building") layer else 1f
                fun p(x: Float, z: Float, y: Float): Offset {
                    val xr = (x * cos(a) - z * sin(a)).toFloat(); val zr = (x * sin(a) + z * cos(a)).toFloat()
                    return Offset(cx + xr, cy - y + zr * 0.3f)
                }
                val corners = listOf(-1f to -1f, 1f to -1f, 1f to 1f, -1f to 1f)
                val top = h * filled
                for (i in 0..3) {
                    val (x0, z0) = corners[i]; val (x1, z1) = corners[(i + 1) % 4]
                    drawLine(color, p(x0 * s, z0 * s, 0f), p(x1 * s, z1 * s, 0f), st.width)
                    drawLine(color, p(x0 * s, z0 * s, top), p(x1 * s, z1 * s, top), st.width)
                    drawLine(color.copy(alpha = .8f), p(x0 * s, z0 * s, 0f), p(x0 * s, z0 * s, top), st.width)
                }
                // linee degli strati già fatti
                var y = h * 0.12f
                while (y < top) {
                    for (i in 0..3) {
                        val (x0, z0) = corners[i]; val (x1, z1) = corners[(i + 1) % 4]
                        drawLine(color.copy(alpha = .25f), p(x0 * s, z0 * s, y), p(x1 * s, z1 * s, y), 1f)
                    }
                    y += h * 0.12f
                }
                // testina di stampa
                if (c.stage == "building") drawCircle(Color.White, 2.5.dp.toPx(), p(s * cos(a * 7).toFloat(), s * 0.6f, top))
            }
            Column(Modifier.weight(1f).padding(start = 12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(when (c.stage) {
                    "building" -> "COSTRUZIONE IN CORSO"
                    "done" -> "MODELLO PRONTO" + (c.version?.let { " · v$it" } ?: "")
                    else -> "COSTRUZIONE NON RIUSCITA"
                }, color = color, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.labelMedium,
                    fontWeight = FontWeight.SemiBold)
                Text(c.title, color = Color.White, style = MaterialTheme.typography.bodyMedium, maxLines = 1)
                Text(when (c.stage) {
                    "done" -> c.parts.takeIf { it.isNotEmpty() }?.joinToString(" · ") ?: c.projectTitle
                    "failed" -> (c.error ?: "") + " · l'Officina sta correggendo"
                    else -> c.projectTitle
                }, color = Color.White.copy(alpha = .6f), style = MaterialTheme.typography.bodySmall, maxLines = 2)
                if (c.stage == "done" && onOpen != null) TextButton(onClick = onOpen,
                    contentPadding = androidx.compose.foundation.layout.PaddingValues(0.dp)) {
                    Text("Guarda l'ologramma ›", color = color, fontFamily = FontFamily.Monospace)
                }
            }
            if (c.stage != "building") IconButton(onClick = onDismiss) {
                Icon(Icons.Outlined.Close, "Chiudi", tint = Color.White.copy(alpha = .6f))
            }
        }
    }
}

package com.alfred.app.ui.components

import android.graphics.Paint
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.alfred.app.ui.theme.Divider
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeLight
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary

/** Animazione 0→1 all'ingresso del grafico. */
@Composable
private fun rememberGrow(key: Any?): Animatable<Float, *> {
    val a = remember(key) { Animatable(0f) }
    LaunchedEffect(key) { a.animateTo(1f, tween(700)) }
    return a
}

/**
 * Istogramma a barre con etichette sotto, valore sopra e (opzionale) un obiettivo per barra
 * disegnato come linea tratteggiata. Le barre sopra l'obiettivo diventano arancio scuro.
 */
@Composable
fun BarChart(
    values: List<Float>,
    labels: List<String>,
    modifier: Modifier = Modifier,
    targets: List<Float>? = null,
    highlightIndex: Int? = null,
    height: Dp = 170.dp,
    valueText: (Float) -> String = { if (it <= 0f) "" else it.toInt().toString() },
) {
    val grow = rememberGrow(values)
    val maxV = (values + (targets ?: emptyList())).maxOrNull()?.takeIf { it > 0f } ?: 1f
    val textColor = TextSecondary.toArgb()
    Column(modifier) {
        Canvas(Modifier.fillMaxWidth().height(height)) {
            val n = values.size.coerceAtLeast(1)
            val slot = size.width / n
            val barW = slot * 0.52f
            val top = 18.dp.toPx()
            val chartH = size.height - top
            val paint = Paint().apply {
                isAntiAlias = true; textAlign = Paint.Align.CENTER
                textSize = 10.sp.toPx(); color = textColor
            }
            // linea base
            drawLine(Divider, Offset(0f, size.height), Offset(size.width, size.height), strokeWidth = 1.dp.toPx())
            values.forEachIndexed { i, v ->
                val cx = slot * i + slot / 2
                val h = chartH * (v / maxV) * grow.value
                val target = targets?.getOrNull(i) ?: 0f
                val over = target > 0f && v > target * 1.05f
                val color = when {
                    over -> OrangeDark
                    i == highlightIndex -> Orange
                    else -> Orange.copy(alpha = 0.55f)
                }
                // sfondo barra (slot)
                drawRoundRect(
                    OrangeSoft, topLeft = Offset(cx - barW / 2, top), size = Size(barW, chartH),
                    cornerRadius = CornerRadius(barW / 3),
                )
                if (h > 0f) drawRoundRect(
                    color, topLeft = Offset(cx - barW / 2, size.height - h), size = Size(barW, h),
                    cornerRadius = CornerRadius(barW / 3),
                )
                if (target > 0f) {
                    val ty = size.height - chartH * (target / maxV)
                    drawLine(
                        OrangeDark, Offset(cx - slot * 0.4f, ty), Offset(cx + slot * 0.4f, ty),
                        strokeWidth = 2.dp.toPx(),
                        pathEffect = PathEffect.dashPathEffect(floatArrayOf(6f, 6f)),
                    )
                }
                val label = valueText(v)
                if (label.isNotEmpty()) drawContext.canvas.nativeCanvas.drawText(
                    label, cx, (size.height - h - 4.dp.toPx()).coerceAtLeast(paint.textSize), paint,
                )
            }
        }
        Row(Modifier.fillMaxWidth().padding(top = 6.dp)) {
            labels.forEachIndexed { i, l ->
                Text(
                    l, modifier = Modifier.weight(1f), textAlign = TextAlign.Center,
                    style = MaterialTheme.typography.labelSmall,
                    color = if (i == highlightIndex) OrangeDark else TextSecondary,
                    fontWeight = if (i == highlightIndex) FontWeight.Bold else FontWeight.Normal,
                )
            }
        }
    }
}

/** Linea percentuale (0..1) con area sfumata; i punti null (nessun dato) vengono saltati. */
@Composable
fun LineChart(
    points: List<Float?>,
    labels: List<String>,
    modifier: Modifier = Modifier,
    height: Dp = 150.dp,
) {
    val grow = rememberGrow(points)
    val textColor = TextSecondary.toArgb()
    Column(modifier) {
        Canvas(Modifier.fillMaxWidth().height(height)) {
            val left = 30.dp.toPx()
            val top = 8.dp.toPx()
            val w = size.width - left
            val h = size.height - top
            val paint = Paint().apply {
                isAntiAlias = true; textSize = 10.sp.toPx(); color = textColor; textAlign = Paint.Align.RIGHT
            }
            // griglia 0 / 50 / 100 %
            listOf(0f, 0.5f, 1f).forEach { g ->
                val y = top + h * (1 - g)
                drawLine(Divider, Offset(left, y), Offset(size.width, y), strokeWidth = 1.dp.toPx(),
                    pathEffect = if (g == 0f) null else PathEffect.dashPathEffect(floatArrayOf(8f, 8f)))
                drawContext.canvas.nativeCanvas.drawText("${(g * 100).toInt()}%", left - 6.dp.toPx(), y + 4.dp.toPx(), paint)
            }
            val n = points.size
            if (n == 0) return@Canvas
            val step = if (n == 1) 0f else w / (n - 1)
            val coords = points.mapIndexedNotNull { i, p ->
                p?.let { Offset(left + step * i, top + h * (1 - it.coerceIn(0f, 1f) * grow.value)) }
            }
            if (coords.isEmpty()) return@Canvas
            val line = Path().apply {
                moveTo(coords.first().x, coords.first().y)
                coords.drop(1).forEach { lineTo(it.x, it.y) }
            }
            val area = Path().apply {
                addPath(line)
                lineTo(coords.last().x, top + h)
                lineTo(coords.first().x, top + h)
                close()
            }
            drawPath(area, Brush.verticalGradient(listOf(Orange.copy(alpha = 0.30f), Color.Transparent), top, top + h))
            drawPath(line, Orange, style = Stroke(width = 3.dp.toPx(), cap = StrokeCap.Round))
            coords.forEachIndexed { i, c ->
                drawCircle(Color.White, 5.dp.toPx(), c)
                drawCircle(if (i == coords.lastIndex) OrangeDark else Orange, 3.5.dp.toPx(), c)
            }
        }
        Row(Modifier.fillMaxWidth().padding(start = 30.dp, top = 6.dp)) {
            labels.forEach { l ->
                Text(
                    l, modifier = Modifier.weight(1f), textAlign = TextAlign.Center,
                    style = MaterialTheme.typography.labelSmall, color = TextSecondary, maxLines = 1,
                )
            }
        }
    }
}

/** Anello di avanzamento con percentuale al centro. */
@Composable
fun ProgressRing(fraction: Float?, label: String, size: Dp = 96.dp) {
    Box(contentAlignment = Alignment.Center, modifier = Modifier.size(size)) {
        CircularProgressIndicator(
            progress = { (fraction ?: 0f).coerceIn(0f, 1f) },
            modifier = Modifier.size(size),
            color = Orange,
            trackColor = OrangeLight,
            strokeWidth = 9.dp,
            strokeCap = StrokeCap.Round,
        )
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text(
                fraction?.let { "${(it * 100).toInt()}%" } ?: "–",
                style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold,
            )
            Text(label, style = MaterialTheme.typography.labelSmall, color = TextSecondary)
        }
    }
}

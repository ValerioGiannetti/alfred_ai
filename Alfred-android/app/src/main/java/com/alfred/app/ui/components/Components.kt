package com.alfred.app.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathOperation
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary

/**
 * Bolla stile WhatsApp: angoli arrotondati + "codina" triangolare in alto
 * a destra (messaggi inviati) o a sinistra (ricevuti).
 */
class BubbleShape(
    private val fromMe: Boolean,
    private val showTail: Boolean = true,
    private val tail: Dp = TailWidth,
    private val radius: Dp = 12.dp,
) : Shape {
    override fun createOutline(size: Size, layoutDirection: LayoutDirection, density: Density): Outline {
        val t = with(density) { tail.toPx() }
        val r = with(density) { radius.toPx() }
        val body = Path()
        val tailPath = Path()
        if (fromMe) {
            val right = size.width - t
            body.addRoundRect(
                RoundRect(
                    Rect(0f, 0f, right, size.height),
                    topLeft = CornerRadius(r),
                    topRight = if (showTail) CornerRadius.Zero else CornerRadius(r),
                    bottomRight = CornerRadius(r),
                    bottomLeft = CornerRadius(r),
                )
            )
            if (showTail) tailPath.apply {
                moveTo(right - 1f, 0f); lineTo(size.width, 0f); lineTo(right - 1f, t * 1.4f); close()
            }
        } else {
            body.addRoundRect(
                RoundRect(
                    Rect(t, 0f, size.width, size.height),
                    topLeft = if (showTail) CornerRadius.Zero else CornerRadius(r),
                    topRight = CornerRadius(r),
                    bottomRight = CornerRadius(r),
                    bottomLeft = CornerRadius(r),
                )
            )
            if (showTail) tailPath.apply {
                moveTo(t + 1f, 0f); lineTo(0f, 0f); lineTo(t + 1f, t * 1.4f); close()
            }
        }
        if (!showTail) return Outline.Generic(body)
        val result = Path()
        result.op(body, tailPath, PathOperation.Union)
        return Outline.Generic(result)
    }

    companion object {
        val TailWidth = 8.dp
    }
}

@Composable
fun Avatar(letter: String, size: Int, background: Color = Orange, foreground: Color = Color.White) {
    Box(
        Modifier.size(size.dp).clip(CircleShape).background(background),
        contentAlignment = Alignment.Center,
    ) {
        Text(letter, color = foreground, fontWeight = FontWeight.Bold, fontSize = (size * 0.45f).sp)
    }
}

@Composable
fun EmptyState(
    icon: ImageVector,
    title: String,
    message: String,
    actionLabel: String? = null,
    onAction: (() -> Unit)? = null,
) {
    Column(
        Modifier.fillMaxSize().padding(32.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Box(
            Modifier.size(88.dp).clip(CircleShape).background(OrangeSoft),
            contentAlignment = Alignment.Center,
        ) { Icon(icon, contentDescription = null, tint = Orange, modifier = Modifier.size(40.dp)) }
        Spacer(Modifier.height(16.dp))
        Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(6.dp))
        Text(message, style = MaterialTheme.typography.bodyMedium, color = TextSecondary, textAlign = TextAlign.Center)
        if (actionLabel != null && onAction != null) {
            Spacer(Modifier.height(16.dp))
            OutlinedButton(onClick = onAction) { Text(actionLabel, color = Orange) }
        }
    }
}

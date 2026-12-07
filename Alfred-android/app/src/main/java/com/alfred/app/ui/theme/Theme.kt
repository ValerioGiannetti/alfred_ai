package com.alfred.app.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val Orange = Color(0xFFFF6D00)
val OrangeDark = Color(0xFFE65100)
val OrangeLight = Color(0xFFFFE0C2)   // bolla messaggi inviati
val OrangeSoft = Color(0xFFFFF3E8)    // superfici evidenziate
val ChatBackground = Color(0xFFFFF8F1)
val TextPrimary = Color(0xFF1F1B16)
val TextSecondary = Color(0xFF7A716A)
val Divider = Color(0xFFEFE7E0)
val Online = Color(0xFF2EB872)
val Danger = Color(0xFFD93025)

private val AlfredColors = lightColorScheme(
    primary = Orange,
    onPrimary = Color.White,
    primaryContainer = OrangeLight,
    onPrimaryContainer = Color(0xFF3E1A00),
    secondary = OrangeDark,
    onSecondary = Color.White,
    secondaryContainer = OrangeSoft,
    onSecondaryContainer = Color(0xFF3E1A00),
    background = Color.White,
    onBackground = TextPrimary,
    surface = Color.White,
    onSurface = TextPrimary,
    surfaceVariant = Color(0xFFF7F2EE),
    onSurfaceVariant = TextSecondary,
    surfaceContainerLow = Color.White,
    surfaceContainer = Color.White,
    surfaceContainerHigh = Color(0xFFFBF7F4),
    outline = Color(0xFFE2D8CF),
    outlineVariant = Divider,
    error = Danger,
)

/** L'app è volutamente solo in tema chiaro: bianco + arancione. */
@Composable
fun AlfredTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = AlfredColors, typography = Typography(), content = content)
}

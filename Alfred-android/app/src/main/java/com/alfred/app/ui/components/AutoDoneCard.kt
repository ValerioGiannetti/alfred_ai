package com.alfred.app.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoMode
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.alfred.app.net.AutonomyDone

/** "Fatto da solo" (autorizzazione permanente): cosa è successo, con Annulla se si può tornare indietro. */
@Composable
fun AutoDoneCard(a: AutonomyDone, onUndo: () -> Unit, onDismiss: () -> Unit, modifier: Modifier = Modifier) {
    val failed = a.status == "failed"
    Card(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(containerColor = if (failed) Color(0xFFFFF1F0) else Color(0xFFF1F8F4)),
        border = BorderStroke(1.dp, if (failed) Color(0xFFF2B8B5) else Color(0xFFB7DFC6)),
    ) {
        Row(Modifier.padding(start = 12.dp, end = 4.dp, top = 6.dp, bottom = 6.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Outlined.AutoMode, null, tint = if (failed) Color(0xFFB3261E) else Color(0xFF1E7A46),
                modifier = Modifier.size(20.dp))
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text(if (failed) "Non riuscito da solo" else "Fatto da solo", fontWeight = FontWeight.SemiBold,
                    style = MaterialTheme.typography.bodyMedium)
                Text(a.message ?: a.title, style = MaterialTheme.typography.bodySmall, maxLines = 2)
                a.ruleId?.let { Text("Autorizzazione n° $it · nel registro", style = MaterialTheme.typography.labelSmall,
                    color = Color(0xFF6B6B6B)) }
            }
            if (a.canUndo && !failed) TextButton(onClick = onUndo) { Text("Annulla") }
            IconButton(onClick = onDismiss) { Icon(Icons.Outlined.Close, "Chiudi", modifier = Modifier.size(18.dp)) }
        }
    }
}

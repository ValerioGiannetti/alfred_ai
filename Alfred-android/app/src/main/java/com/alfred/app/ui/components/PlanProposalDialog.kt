package com.alfred.app.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CalendarMonth
import androidx.compose.material.icons.outlined.FitnessCenter
import androidx.compose.material.icons.outlined.NotificationsActive
import androidx.compose.material.icons.outlined.Restaurant
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.alfred.app.net.Domain
import com.alfred.app.net.WeekPlan
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary

/** Conta le voci con orario valido: diventeranno promemoria settimanali. */
fun WeekPlan.reminderCount(): Int = days.sumOf { d ->
    d.items.count { it.notify && it.time?.trim()?.matches(Regex("""^([01]?\d|2[0-3])[:.]([0-5]\d)$""")) == true }
}

@Composable
fun PlanProposalDialog(
    plan: WeekPlan,
    onConfirm: () -> Unit,
    onReject: () -> Unit,
    onPreview: () -> Unit,
    onLater: () -> Unit,
) {
    val nutrition = plan.domain == Domain.NUTRITION
    AlertDialog(
        onDismissRequest = onLater,
        containerColor = Color.White,
        icon = {
            Icon(
                if (nutrition) Icons.Outlined.Restaurant else Icons.Outlined.FitnessCenter,
                contentDescription = null, tint = Orange,
            )
        },
        title = {
            Text(
                if (nutrition) "Il nutrizionista ha preparato il tuo programma"
                else "Il personal trainer ha preparato la tua scheda",
            )
        },
        text = {
            Column {
                plan.title?.let {
                    Text(it, style = MaterialTheme.typography.titleMedium, color = OrangeDark, fontWeight = FontWeight.SemiBold)
                    Spacer(Modifier.height(6.dp))
                }
                plan.notes?.let {
                    Text(it, style = MaterialTheme.typography.bodyMedium, color = TextSecondary)
                    Spacer(Modifier.height(12.dp))
                }
                plan.startLocalDate()?.let { start ->
                    val today = java.time.LocalDate.now()
                    val label = when (start) {
                        today -> "oggi"
                        today.plusDays(1) -> "domani, " + start.format(java.time.format.DateTimeFormatter.ofPattern("EEEE d MMMM", java.util.Locale.ITALIAN))
                        else -> start.format(java.time.format.DateTimeFormatter.ofPattern("EEEE d MMMM", java.util.Locale.ITALIAN))
                    }
                    ProposalFact(Icons.Outlined.CalendarMonth, "Inizia $label")
                }
                ProposalFact(Icons.Outlined.CalendarMonth, "${plan.days.count { it.items.isNotEmpty() }} giorni pianificati")
                ProposalFact(
                    Icons.Outlined.NotificationsActive,
                    "${plan.reminderCount()} promemoria settimanali" +
                        if (nutrition) " per i pasti" else " per gli allenamenti",
                )
                Spacer(Modifier.height(12.dp))
                Text(
                    "Vuoi avviare il programma? Riceverai le notifiche agli orari previsti.",
                    style = MaterialTheme.typography.bodyMedium,
                )
            }
        },
        confirmButton = {
            Button(
                onClick = onConfirm,
                colors = ButtonDefaults.buttonColors(containerColor = Orange),
                shape = RoundedCornerShape(12.dp),
            ) { Text("Avvia programma") }
        },
        dismissButton = {
            Row(horizontalArrangement = Arrangement.spacedBy(0.dp)) {
                TextButton(onClick = onReject) { Text("Rifiuta", color = Danger) }
                TextButton(onClick = onPreview) { Text("Vedi prima", color = OrangeDark) }
            }
        },
    )
}

@Composable
private fun ProposalFact(icon: ImageVector, text: String) {
    Row(
        Modifier.fillMaxWidth().padding(vertical = 3.dp).clip(RoundedCornerShape(10.dp))
            .background(OrangeSoft).padding(horizontal = 10.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, null, tint = Orange, modifier = Modifier.size(18.dp))
        Spacer(Modifier.width(8.dp))
        Text(text, style = MaterialTheme.typography.bodyMedium)
    }
}

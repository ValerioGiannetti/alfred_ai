package com.alfred.app.ui.components

import androidx.compose.material.icons.outlined.RestartAlt
import androidx.compose.material.icons.outlined.Unsubscribe
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Sms
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Event
import androidx.compose.material.icons.outlined.MailOutline
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.alfred.app.data.ActionFlow
import com.alfred.app.net.ActionProposal
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Online
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import kotlinx.coroutines.delay

/**
 * Conferma di eventi in calendario ed email proposti da Agenda e Comunicazioni.
 * Il server esegue solo dopo "Conferma": qui c'è l'unico pulsante che manda il consenso.
 */
@Composable
fun ActionFlowDialog(
    flow: ActionFlow,
    waiting: Int = 0,
    onConfirm: (ActionProposal) -> Unit,
    onCancel: (ActionProposal) -> Unit,
    onDismiss: () -> Unit,
) {
    val context = LocalContext.current
    when (flow) {
        is ActionFlow.Proposed -> {
            val p = flow.proposal
            var secondsLeft by remember(p.proposalId) {
                mutableIntStateOf(p.expiresAt?.let { ((it - System.currentTimeMillis()) / 1000).toInt() } ?: 600)
            }
            LaunchedEffect(p.proposalId) { while (secondsLeft > 0) { delay(1000); secondsLeft-- } }
            val expired = secondsLeft <= 0
            val email = p.kind == "email.send"
            val delete = p.kind in DESTRUCTIVE
            val ui = kindUi(p.kind)
            AlertDialog(
                onDismissRequest = {},
                containerColor = Color.White,
                icon = {
                    Icon(
                        ui.icon,
                        null, tint = if (delete) Danger else Orange,
                    )
                },
                title = {
                    Text(ui.question)
                },
                text = {
                    Column(
                        Modifier.heightIn(max = 380.dp).verticalScroll(rememberScrollState()),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        val head = listOfNotNull(p.agent, if (waiting > 0) "1 di ${waiting + 1}" else null)
                        if (head.isNotEmpty()) Text(head.joinToString(" · "),
                            style = MaterialTheme.typography.labelMedium, color = Orange)
                        Text(p.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                        p.details.forEachIndexed { i, d ->
                            // nel caso dell'email il quarto dettaglio è il testo: lo mostro come anteprima
                            val isBody = email && i == p.details.lastIndex - 1
                            Text(
                                d,
                                style = if (isBody) MaterialTheme.typography.bodyMedium else MaterialTheme.typography.bodySmall,
                                color = if (isBody) MaterialTheme.colorScheme.onSurface else TextSecondary,
                                modifier = if (isBody) Modifier.fillMaxWidth()
                                    .background(OrangeSoft, RoundedCornerShape(8.dp)).padding(10.dp) else Modifier,
                            )
                        }
                        Text(
                            if (expired) "Proposta scaduta: chiedi di nuovo ad Alfred."
                            else "Valida ancora ${secondsLeft / 60}:${"%02d".format(secondsLeft % 60)}",
                            style = MaterialTheme.typography.labelSmall, color = if (expired) Danger else TextSecondary,
                        )
                    }
                },
                confirmButton = {
                    Button(
                        onClick = { onConfirm(p) }, enabled = !expired,
                        colors = ButtonDefaults.buttonColors(containerColor = if (delete) Danger else Orange),
                    ) { Text(ui.button) }
                },
                dismissButton = {
                    TextButton(onClick = { onCancel(p) }) {
                        Text(if (email) "Non inviare" else "Annulla", color = TextSecondary)
                    }
                },
            )
        }

        is ActionFlow.Executing -> AlertDialog(
            onDismissRequest = {},
            containerColor = Color.White,
            icon = { CircularProgressIndicator(color = Orange, modifier = Modifier.size(32.dp)) },
            title = { Text(kindUi(flow.proposal.kind).working) },
            text = { Text(flow.proposal.title) },
            confirmButton = {},
        )

        is ActionFlow.Done -> {
            val r = flow.result
            LaunchedEffect(r.proposalId) {
                // chiamata e messaggi (contacts.py): confermato, si apre subito il telefono / WhatsApp / SMS
                r.url?.let { u -> phoneIntent(u)?.let { runCatching { context.startActivity(it) } } }
                delay(4000); onDismiss()
            } // si chiude da solo
            AlertDialog(
                onDismissRequest = onDismiss,
                containerColor = Color.White,
                icon = { Icon(Icons.Outlined.CheckCircle, null, tint = Online) },
                title = { Text("Fatto") },
                text = { Text(r.message) },
                confirmButton = {
                    if (r.url != null) TextButton(onClick = {
                        runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(r.url))) }
                        onDismiss()
                    }) { Text("Apri", color = Orange) }
                    else TextButton(onClick = onDismiss) { Text("OK", color = Orange) }
                },
            )
        }

        is ActionFlow.Failed -> AlertDialog(
            onDismissRequest = onDismiss,
            containerColor = Color.White,
            icon = { Icon(Icons.Outlined.ErrorOutline, null, tint = Danger) },
            title = { Text("Non è andata a buon fine") },
            text = { Text(flow.message) },
            confirmButton = { TextButton(onClick = onDismiss) { Text("OK", color = Orange) } },
        )
    }
}


/** tel: → telefono con il numero pronto; smsto: → SMS con il testo; wa.me → WhatsApp con il testo. */
private fun phoneIntent(url: String): Intent? = when {
    url.startsWith("tel:") -> Intent(Intent.ACTION_DIAL, Uri.parse(url))
    url.startsWith("smsto:") -> {
        val u = Uri.parse(url)
        Intent(Intent.ACTION_SENDTO, Uri.parse(url.substringBefore('?')))
            .putExtra("sms_body", u.getQueryParameter("body") ?: "")
    }
    url.startsWith("https://wa.me/") -> Intent(Intent.ACTION_VIEW, Uri.parse(url))
    else -> null
}?.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

/** Azioni che tolgono qualcosa: pulsante rosso. */
private val DESTRUCTIVE = setOf("calendar.delete", "plan.delete", "study.delete", "server.restart", "email.unsubscribe")

private data class KindUi(
    val icon: androidx.compose.ui.graphics.vector.ImageVector,
    val question: String,
    val button: String,
    val working: String,
)

/** Testi e icona per ogni tipo di proposta; un tipo nuovo e sconosciuto ha comunque una domanda neutra. */
private fun kindUi(kind: String): KindUi = when (kind) {
    "calendar.create" -> KindUi(Icons.Outlined.Event, "Aggiungo in calendario?", "Conferma", "Aggiorno il calendario…")
    "calendar.update" -> KindUi(Icons.Outlined.Event, "Modifico l'evento?", "Conferma", "Aggiorno il calendario…")
    "calendar.delete" -> KindUi(Icons.Outlined.DeleteOutline, "Cancello l'evento?", "Cancella", "Aggiorno il calendario…")
    "email.send" -> KindUi(Icons.Outlined.MailOutline, "Invio questa email?", "Invia", "Invio…")
    "email.unsubscribe" -> KindUi(Icons.Outlined.Unsubscribe, "Ti disiscrivo?", "Disiscrivimi", "Disiscrizione in corso…")
    "plan.delete" -> KindUi(Icons.Outlined.DeleteOutline, "Elimino il programma?", "Elimina", "Elimino il programma…")
    "study.delete" -> KindUi(Icons.Outlined.DeleteOutline, "Elimino il percorso?", "Elimina", "Elimino il percorso…")
    "phone.call" -> KindUi(Icons.Outlined.Call, "Chiamo?", "Chiama", "Apro il telefono…")
    "phone.message" -> KindUi(Icons.Outlined.Sms, "Mando questo messaggio?", "Apri e invia", "Apro i messaggi…")
    "server.restart" -> KindUi(Icons.Outlined.RestartAlt, "Riavvio il container?", "Riavvia", "Riavvio in corso…")
    else -> KindUi(Icons.Outlined.CheckCircle, "Confermi?", "Conferma", "Un momento…")
}

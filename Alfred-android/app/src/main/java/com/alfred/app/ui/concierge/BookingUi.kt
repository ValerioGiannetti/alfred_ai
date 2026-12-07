package com.alfred.app.ui.concierge

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CalendarMonth
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.HourglassTop
import androidx.compose.material.icons.automirrored.outlined.OpenInNew
import androidx.compose.material.icons.outlined.Remove
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.VerifiedUser
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DatePicker
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.DateRangePicker
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SelectableDates
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.material3.rememberDateRangePickerState
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.alfred.app.data.BookingFlow
import com.alfred.app.net.BookRequest
import com.alfred.app.net.BookingProposal
import com.alfred.app.net.ConciergeCard
import com.alfred.app.net.ConciergeType
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Online
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import kotlinx.coroutines.delay
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Locale

private val TIMES = listOf("12:30", "13:00", "13:30", "19:30", "20:00", "20:30", "21:00", "21:30")
private val DAY_FMT = DateTimeFormatter.ofPattern("EEE d MMM", Locale.ITALY)

@OptIn(ExperimentalMaterial3Api::class)
private object FutureDates : SelectableDates {
    override fun isSelectableDate(utcTimeMillis: Long): Boolean =
        utcTimeMillis >= LocalDate.now().atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli()
}

private fun Long.toLocalDate(): LocalDate = Instant.ofEpochMilli(this).atZone(ZoneOffset.UTC).toLocalDate()

/**
 * Modulo di prenotazione. NON prenota: chiede al server una proposta,
 * che va poi confermata esplicitamente in [BookingFlowDialog].
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun BookingFormSheet(card: ConciergeCard, onDismiss: () -> Unit, onSubmit: (BookRequest) -> Unit) {
    val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val isHotel = card.type == ConciergeType.HOTEL
    val isEvent = card.type == ConciergeType.EVENT
    val eventDay = card.startsAt?.let { Instant.ofEpochMilli(it).atZone(ZoneId.systemDefault()).toLocalDate() }

    var date by remember { mutableStateOf(eventDay ?: LocalDate.now()) }
    var checkOut by remember { mutableStateOf(LocalDate.now().plusDays(1)) }
    var time by remember { mutableStateOf(if (isEvent) null else "20:30") }
    var people by remember { mutableIntStateOf(2) }
    var notes by remember { mutableStateOf("") }
    var pickDate by remember { mutableStateOf(false) }

    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = sheet, containerColor = Color.White) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp).navigationBarsPadding().padding(bottom = 16.dp),
        ) {
            Text("Prenota", style = MaterialTheme.typography.labelLarge, color = TextSecondary)
            Text(card.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(16.dp))

            // ---- data ----
            if (!isEvent) {
                Text(if (isHotel) "Soggiorno" else "Giorno", style = MaterialTheme.typography.labelLarge)
                Row(
                    Modifier.fillMaxWidth().padding(top = 6.dp).background(OrangeSoft, RoundedCornerShape(12.dp))
                        .clickable { pickDate = true }.padding(14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(Icons.Outlined.CalendarMonth, null, tint = Orange)
                    Spacer(Modifier.width(10.dp))
                    Text(
                        if (isHotel) "${date.format(DAY_FMT)} → ${checkOut.format(DAY_FMT)} · ${java.time.temporal.ChronoUnit.DAYS.between(date, checkOut)} notti"
                        else date.format(DAY_FMT),
                        fontWeight = FontWeight.SemiBold,
                    )
                }
            } else if (eventDay != null) {
                Text("Evento del ${eventDay.format(DAY_FMT)}", color = OrangeDark, fontWeight = FontWeight.SemiBold)
            }

            // ---- ora (ristoranti ed esperienze) ----
            if (!isHotel && !isEvent) {
                Spacer(Modifier.height(14.dp))
                Text("Ora", style = MaterialTheme.typography.labelLarge)
                LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 6.dp)) {
                    items(TIMES) { t ->
                        FilterChip(
                            selected = time == t, onClick = { time = t }, label = { Text(t) },
                            colors = FilterChipDefaults.filterChipColors(selectedContainerColor = Orange, selectedLabelColor = Color.White),
                        )
                    }
                }
            }

            // ---- persone ----
            Spacer(Modifier.height(14.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    when { isHotel -> "Ospiti"; isEvent -> "Biglietti"; else -> "Persone" },
                    style = MaterialTheme.typography.labelLarge, modifier = Modifier.weight(1f),
                )
                IconButton(onClick = { if (people > 1) people-- }) { Icon(Icons.Outlined.Remove, "Meno") }
                Text("$people", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                IconButton(onClick = { if (people < 20) people++ }) { Icon(Icons.Outlined.Add, "Più") }
            }

            OutlinedTextField(
                value = notes, onValueChange = { notes = it.take(300) },
                label = { Text("Note (allergie, tavolo all'aperto…)") },
                modifier = Modifier.fillMaxWidth(), maxLines = 3,
            )
            Spacer(Modifier.height(16.dp))
            Text(
                "Il concierge prepara la prenotazione e te la mostra: non viene fatto nulla senza la tua conferma.",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary,
            )
            Spacer(Modifier.height(12.dp))
            Button(
                onClick = {
                    onSubmit(
                        BookRequest(
                            cardId = card.id,
                            date = if (isHotel) null else date.toString(),
                            time = time,
                            partySize = people,
                            checkIn = if (isHotel) date.toString() else null,
                            checkOut = if (isHotel) checkOut.toString() else null,
                            notes = notes.ifBlank { null },
                        )
                    )
                },
                enabled = !isHotel || checkOut.isAfter(date),
                colors = ButtonDefaults.buttonColors(containerColor = Orange),
                shape = RoundedCornerShape(14.dp),
                modifier = Modifier.fillMaxWidth().height(52.dp),
            ) { Text("Prepara la prenotazione", fontWeight = FontWeight.SemiBold) }
        }
    }

    if (pickDate) {
        if (isHotel) {
            val range = rememberDateRangePickerState(
                initialSelectedStartDateMillis = date.atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli(),
                initialSelectedEndDateMillis = checkOut.atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli(),
                selectableDates = FutureDates,
            )
            DatePickerDialog(
                onDismissRequest = { pickDate = false },
                confirmButton = {
                    TextButton(onClick = {
                        range.selectedStartDateMillis?.let { date = it.toLocalDate() }
                        range.selectedEndDateMillis?.let { checkOut = it.toLocalDate() }
                        pickDate = false
                    }) { Text("OK", color = Orange) }
                },
            ) { DateRangePicker(state = range, modifier = Modifier.height(480.dp)) }
        } else {
            val single = rememberDatePickerState(
                initialSelectedDateMillis = date.atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli(),
                selectableDates = FutureDates,
            )
            DatePickerDialog(
                onDismissRequest = { pickDate = false },
                confirmButton = {
                    TextButton(onClick = {
                        single.selectedDateMillis?.let { date = it.toLocalDate() }
                        pickDate = false
                    }) { Text("OK", color = Orange) }
                },
            ) { DatePicker(state = single) }
        }
    }
}

/**
 * Proposta → consenso → esito. Il pulsante di conferma si abilita solo dopo aver spuntato
 * la casella di consenso: è l'unico punto dell'app che autorizza una prenotazione.
 */
@Composable
fun BookingFlowDialog(
    flow: BookingFlow,
    onConfirm: (BookingProposal) -> Unit,
    onCancel: (BookingProposal) -> Unit,
    onDismiss: () -> Unit,
) {
    val context = LocalContext.current
    when (flow) {
        is BookingFlow.Requesting, is BookingFlow.Executing -> AlertDialog(
            onDismissRequest = {},
            containerColor = Color.White,
            icon = { CircularProgressIndicator(color = Orange, modifier = Modifier.size(32.dp)) },
            title = { Text(if (flow is BookingFlow.Requesting) "Preparo la prenotazione…" else "Prenoto…") },
            text = {
                Text(
                    when (flow) {
                        is BookingFlow.Requesting -> flow.cardTitle
                        is BookingFlow.Executing -> flow.proposal.title.orEmpty()
                        else -> ""
                    }
                )
            },
            confirmButton = {},
        )

        is BookingFlow.Proposed -> {
            val p = flow.proposal
            var consent by remember(p.proposalId) { mutableStateOf(false) }
            var secondsLeft by remember(p.proposalId) {
                mutableIntStateOf(p.expiresAt?.let { ((it - System.currentTimeMillis()) / 1000).toInt() } ?: 600)
            }
            LaunchedEffect(p.proposalId) {
                while (secondsLeft > 0) { delay(1000); secondsLeft-- }
            }
            val expired = secondsLeft <= 0
            AlertDialog(
                onDismissRequest = { onCancel(p) },
                containerColor = Color.White,
                icon = { Icon(Icons.Outlined.VerifiedUser, null, tint = Orange) },
                title = { Text("Confermi la prenotazione?") },
                text = {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        p.title?.let { Text(it, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold) }
                        Text(p.summary)
                        p.priceText?.let { Text("Prezzo: $it", fontWeight = FontWeight.SemiBold, color = OrangeDark) }
                        p.cancellation?.let { Text("Cancellazione: $it", style = MaterialTheme.typography.bodySmall) }
                        Text(
                            when (p.mode) {
                                "instant" -> "Prenotazione diretta: verrà confermata subito."
                                "request" -> "Richiesta al locale: ti avviso quando conferma."
                                else -> "Si aprirà la pagina ufficiale per completare la prenotazione."
                            },
                            style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                        )
                        Row(
                            Modifier.fillMaxWidth().clickable(enabled = !expired) { consent = !consent },
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Checkbox(
                                checked = consent, onCheckedChange = { consent = it }, enabled = !expired,
                                colors = CheckboxDefaults.colors(checkedColor = Orange),
                            )
                            Text("Autorizzo Alfred a procedere con questa prenotazione", style = MaterialTheme.typography.bodyMedium)
                        }
                        Text(
                            if (expired) "Proposta scaduta: chiedila di nuovo." else "Valida ancora ${secondsLeft / 60}:${"%02d".format(secondsLeft % 60)}",
                            style = MaterialTheme.typography.labelSmall, color = if (expired) Danger else TextSecondary,
                        )
                    }
                },
                confirmButton = {
                    Button(
                        onClick = { onConfirm(p) }, enabled = consent && !expired,
                        colors = ButtonDefaults.buttonColors(containerColor = Orange),
                    ) { Text("Conferma prenotazione") }
                },
                dismissButton = { TextButton(onClick = { onCancel(p) }) { Text("Annulla", color = TextSecondary) } },
            )
        }

        is BookingFlow.Done -> {
            val r = flow.result
            // handoff: apri subito la pagina ufficiale
            LaunchedEffect(r.proposalId) {
                if (r.status == "handoff" && r.url != null) {
                    runCatching {
                        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(r.url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                    }
                }
            }
            AlertDialog(
                onDismissRequest = onDismiss,
                containerColor = Color.White,
                icon = {
                    Icon(
                        when (r.status) {
                            "confirmed" -> Icons.Outlined.CheckCircle
                            "pending" -> Icons.Outlined.HourglassTop
                            "handoff" -> Icons.AutoMirrored.Outlined.OpenInNew
                            else -> Icons.Outlined.ErrorOutline
                        },
                        null,
                        tint = when (r.status) { "confirmed" -> Online; "failed" -> Danger; else -> Orange },
                    )
                },
                title = {
                    Text(
                        when (r.status) {
                            "confirmed" -> "Prenotazione confermata"
                            "pending" -> "Richiesta inviata"
                            "handoff" -> "Completa sulla pagina ufficiale"
                            else -> "Prenotazione non riuscita"
                        }
                    )
                },
                text = {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(r.message)
                        r.reference?.let { Text("Codice: $it", fontWeight = FontWeight.SemiBold) }
                    }
                },
                confirmButton = {
                    if (r.status == "handoff" && r.url != null) {
                        OutlinedButton(onClick = {
                            runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(r.url))) }
                        }) { Text("Riapri la pagina", color = Orange) }
                    } else TextButton(onClick = onDismiss) { Text("OK", color = Orange) }
                },
                dismissButton = {
                    if (r.status == "handoff") TextButton(onClick = onDismiss) { Text("Chiudi", color = TextSecondary) }
                },
            )
        }

        is BookingFlow.Failed -> AlertDialog(
            onDismissRequest = onDismiss,
            containerColor = Color.White,
            icon = { Icon(Icons.Outlined.ErrorOutline, null, tint = Danger) },
            title = { Text("Prenotazione non disponibile") },
            text = { Text(flow.message) },
            confirmButton = { TextButton(onClick = onDismiss) { Text("OK", color = Orange) } },
        )
    }
}

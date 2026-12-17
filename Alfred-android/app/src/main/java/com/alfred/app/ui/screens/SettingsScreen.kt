package com.alfred.app.ui.screens

import android.annotation.SuppressLint
import android.content.Intent
import android.net.Uri
import android.os.PowerManager
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Insights
import androidx.compose.material.icons.outlined.AutoMode
import androidx.compose.material.icons.outlined.CleaningServices
import androidx.compose.material.icons.outlined.SystemUpdate
import androidx.compose.material.icons.outlined.Alarm
import androidx.compose.material.icons.outlined.Contacts
import androidx.compose.material.icons.outlined.Place
import androidx.compose.material.icons.outlined.FavoriteBorder
import androidx.compose.material.icons.outlined.BatteryAlert
import androidx.compose.material.icons.outlined.Cloud
import androidx.compose.material.icons.outlined.Fingerprint
import androidx.compose.material.icons.outlined.NotificationsActive
import androidx.compose.material.icons.outlined.MonitorWeight
import androidx.compose.material.icons.outlined.PlayCircle
import androidx.compose.material.icons.outlined.Lock
import com.alfred.app.container
import androidx.compose.foundation.clickable
import androidx.compose.material3.TextButton
import androidx.compose.runtime.DisposableEffect
import androidx.compose.material.icons.outlined.VpnKey
import androidx.compose.material.icons.outlined.RecordVoiceOver
import androidx.compose.material.icons.outlined.Visibility
import androidx.compose.material.icons.outlined.VisibilityOff
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material.icons.outlined.Event
import androidx.compose.material.icons.outlined.WbSunny
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.BuildConfig
import com.alfred.app.data.AppSettings
import com.alfred.app.net.ConnectionState
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Divider
import com.alfred.app.ui.theme.Online
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import com.alfred.app.voice.ListenState
import com.alfred.app.voice.ListenerController

@Composable
fun SettingsScreen(vm: MainViewModel, padding: PaddingValues) {
    val settings = vm.settings.collectAsStateWithLifecycle().value ?: AppSettings()
    val connection by vm.connection.collectAsStateWithLifecycle()
    val listen by vm.listenState.collectAsStateWithLifecycle()

    Column(
        Modifier
            .fillMaxSize()
            .background(Color(0xFFFCFAF8))
            .padding(padding)
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        ServerSection(settings, connection, onSave = vm::saveServer, onReconnect = vm::reconnect)
        SecuritySection(settings)
        GoogleSection(vm)
        BriefingSection(settings, vm)
        RemindersSection(settings, vm)
        HealthSection(settings, vm)
        ContactsSection(settings, vm)
        DeviceSection(settings, vm)
        PlacesSection()
        AppNotifySection()
        ProfileSection(settings, vm)
        VoiceSection(settings, listen, vm)
        AlfredVoiceSection(settings, vm)
        MyVoiceSection(settings, vm)
        AutonomySection(vm)
        CleanupSection()
        UsageSection(vm)
        UpdateSection(settings, vm)
    }
}

@Composable
private fun Section(title: String, icon: ImageVector, content: @Composable () -> Unit) {
    Card(
        shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = Color.White),
        border = BorderStroke(1.dp, Divider),
        elevation = CardDefaults.cardElevation(0.dp),
    ) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(34.dp).clip(CircleShape).background(OrangeSoft), contentAlignment = Alignment.Center) {
                    Icon(icon, null, tint = Orange, modifier = Modifier.size(20.dp))
                }
                Spacer(Modifier.width(10.dp))
                Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            }
            Spacer(Modifier.height(14.dp))
            content()
        }
    }
}

@Composable
private fun fieldColors() = OutlinedTextFieldDefaults.colors(
    focusedBorderColor = Orange,
    focusedLabelColor = Orange,
    cursorColor = Orange,
)

@Composable
private fun ServerSection(
    settings: AppSettings,
    connection: ConnectionState,
    onSave: (String, String) -> Unit,
    onReconnect: () -> Unit,
) {
    var url by rememberSaveable(settings.serverUrl) { mutableStateOf(settings.serverUrl) }
    var token by rememberSaveable(settings.authToken) { mutableStateOf(settings.authToken) }
    var showToken by rememberSaveable { mutableStateOf(false) }
    val urlValid = url.startsWith("wss://") || url.startsWith("ws://")
    val dirty = url != settings.serverUrl || token != settings.authToken

    Section("Server agent AI", Icons.Outlined.Cloud) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            val (color, label) = when (connection) {
                ConnectionState.CONNECTED -> Online to "Connesso"
                ConnectionState.CONNECTING -> Orange to "Connessione in corso…"
                ConnectionState.DISCONNECTED -> Danger to "Non connesso"
            }
            Box(Modifier.size(10.dp).clip(CircleShape).background(color))
            Spacer(Modifier.width(8.dp))
            Text(label, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
            OutlinedButton(onClick = onReconnect) { Text("Riconnetti", color = Orange) }
        }
        Spacer(Modifier.height(12.dp))
        OutlinedTextField(
            value = url,
            onValueChange = { url = it.trim() },
            label = { Text("URL WebSocket") },
            placeholder = { Text("wss://server.example.com/ws") },
            singleLine = true,
            isError = url.isNotEmpty() && !urlValid,
            supportingText = { if (url.isNotEmpty() && !urlValid) Text("Deve iniziare con wss://") },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
            colors = fieldColors(),
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = token,
            onValueChange = { token = it },
            label = { Text("Token di accesso (Bearer)") },
            leadingIcon = { Icon(Icons.Outlined.VpnKey, null) },
            trailingIcon = {
                IconButton(onClick = { showToken = !showToken }) {
                    Icon(if (showToken) Icons.Outlined.VisibilityOff else Icons.Outlined.Visibility, "Mostra token")
                }
            },
            visualTransformation = if (showToken) VisualTransformation.None else PasswordVisualTransformation(),
            singleLine = true,
            colors = fieldColors(),
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(12.dp))
        Button(
            onClick = { onSave(url, token) },
            enabled = dirty && urlValid,
            colors = ButtonDefaults.buttonColors(containerColor = Orange),
            shape = RoundedCornerShape(12.dp),
            modifier = Modifier.fillMaxWidth(),
        ) { Text("Salva e connetti") }
    }
}

@SuppressLint("BatteryLife")
@Composable
private fun VoiceSection(settings: AppSettings, listen: ListenState, vm: MainViewModel) {
    val context = LocalContext.current
    var threshold by rememberSaveable(settings.wakeThreshold) { mutableFloatStateOf(settings.wakeThreshold) }

    Section("Assistente vocale", Icons.Outlined.RecordVoiceOver) {
        SwitchRow(
            title = "Modalità sempre in ascolto",
            subtitle = if (!settings.alwaysListening) "Disattivata: il microfono resta spento. Puoi sempre parlare con il tasto 🎤 della chat."
            else when (listen) {
                ListenState.WAKE -> "In ascolto: di' \"Alfred\""
                ListenState.LOADING -> "Caricamento modello…"
                ListenState.ENROLLING -> "Registrazione della voce in corso…"
                ListenState.TESTING -> "Prova del riconoscimento in corso…"
                ListenState.ERROR -> "Errore: controlla il modello Vosk"
                ListenState.COMMAND -> "Ti sto ascoltando…"
                ListenState.SPEAKING -> "Sto rispondendo…"
                ListenState.OFF -> "Attivazione…"
            } + " Disattivala per spegnere il microfono.",
            checked = settings.alwaysListening,
            onChange = { vm.setAlwaysListening(it) },
        )
        HorizontalDivider(Modifier.padding(vertical = 10.dp), color = Divider)
        SwitchRow(
            title = "Risposte vocali",
            subtitle = "Legge ad alta voce le risposte ai comandi vocali",
            checked = settings.ttsEnabled,
            onChange = { vm.setTts(it) },
        )
        HorizontalDivider(Modifier.padding(vertical = 10.dp), color = Divider)
        Text("Sensibilità parola \"Alfred\"", style = MaterialTheme.typography.bodyLarge)
        Text(
            "Soglia di confidenza: ${"%.2f".format(threshold)} — più alta = meno falsi positivi",
            style = MaterialTheme.typography.bodySmall, color = TextSecondary,
        )
        Slider(
            value = threshold,
            onValueChange = { threshold = it },
            onValueChangeFinished = { vm.setWakeThreshold(threshold) },
            valueRange = 0.5f..0.98f,
            colors = SliderDefaults.colors(thumbColor = Orange, activeTrackColor = Orange),
        )
        HorizontalDivider(Modifier.padding(vertical = 10.dp), color = Divider)

        val pm = context.getSystemService(PowerManager::class.java)
        val ignoring = pm.isIgnoringBatteryOptimizations(context.packageName)
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Outlined.BatteryAlert, null, tint = if (ignoring) Online else Orange)
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text("Ottimizzazione batteria", style = MaterialTheme.typography.bodyLarge)
                Text(
                    if (ignoring) "Esclusa: l'ascolto non verrà interrotto"
                    else "Consigliato escludere Alfred per l'ascolto continuo",
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                )
            }
            if (!ignoring) OutlinedButton(onClick = {
                runCatching {
                    context.startActivity(
                        Intent(android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS)
                            .setData(Uri.parse("package:${context.packageName}"))
                    )
                }
            }) { Text("Escludi", color = Orange) }
        }
    }
}

@Composable
private fun SwitchRow(title: String, subtitle: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge)
            Text(subtitle, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        }
        Switch(
            checked = checked,
            onCheckedChange = onChange,
            colors = SwitchDefaults.colors(checkedTrackColor = Orange, checkedThumbColor = Color.White),
        )
    }
}

// ---------------------------------------------------------------------------
// La mia voce: registrazione impronta + verifica del parlante
// ---------------------------------------------------------------------------

@Composable
private fun MyVoiceSection(settings: AppSettings, vm: MainViewModel) {
    val context = LocalContext.current
    val enroll by vm.enrollProgress.collectAsStateWithLifecycle()
    val lastCheck by vm.lastVoiceCheck.collectAsStateWithLifecycle()
    var showDialog by rememberSaveable { mutableStateOf(false) }
    var showTest by rememberSaveable { mutableStateOf(false) }
    var spkThreshold by rememberSaveable(settings.speakerThreshold) { mutableFloatStateOf(settings.speakerThreshold) }
    var cmdThreshold by rememberSaveable(settings.commandSpeakerThreshold) { mutableFloatStateOf(settings.commandSpeakerThreshold) }
    val profile = settings.voiceProfile

    val micLauncher = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            com.alfred.app.voice.ListenerStateBus.setEnroll(null)
            showDialog = true
            ListenerController.startEnrollment(context)
        }
    }
    val startEnroll = {
        if (ListenerController.hasMicPermission(context)) {
            com.alfred.app.voice.ListenerStateBus.setEnroll(null)
            showDialog = true
            ListenerController.startEnrollment(context)
        } else {
            micLauncher.launch(android.Manifest.permission.RECORD_AUDIO)
        }
    }

    Section("La mia voce", Icons.Outlined.Fingerprint) {
        Text(
            if (profile == null) "Nessuna voce registrata. Registrala per far rispondere Alfred solo a te."
            else "Voce registrata il " +
                java.text.SimpleDateFormat("d MMM yyyy", java.util.Locale.ITALY).format(java.util.Date(profile.createdAt)) +
                ": ${profile.phraseSamples} frasi (${"%.0f".format(profile.phraseSeconds)} s di voce), " +
                "${profile.verifySamples} comandi di verifica, ${profile.samples} \"Alfred\"." +
                when (profile.quality) {
                    "good" -> " Qualità: buona."
                    "fair" -> " Qualità: discreta."
                    "poor" -> " Qualità: bassa, ti consiglio di registrare di nuovo in silenzio."
                    else -> " Registra di nuovo per la nuova taratura con i comandi di verifica."
                },
            style = MaterialTheme.typography.bodyMedium,
            color = TextSecondary,
        )
        Spacer(Modifier.height(12.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(
                onClick = startEnroll,
                colors = ButtonDefaults.buttonColors(containerColor = Orange),
                shape = RoundedCornerShape(12.dp),
            ) { Text(if (profile == null) "Registra la mia voce" else "Registra di nuovo") }
            if (profile != null) OutlinedButton(onClick = { vm.clearVoiceProfile() }) {
                Text("Elimina", color = Danger)
            }
        }
        if (profile != null) {
            Spacer(Modifier.height(8.dp))
            OutlinedButton(
                onClick = {
                    if (ListenerController.hasMicPermission(context)) {
                        com.alfred.app.voice.ListenerStateBus.clearCheck() // niente risultati vecchi nella prova
                        showTest = true
                        ListenerController.startVoiceTest(context)
                    } else micLauncher.launch(android.Manifest.permission.RECORD_AUDIO)
                },
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth(),
            ) { Text("Prova il riconoscimento", color = Orange) }
        }

        HorizontalDivider(Modifier.padding(vertical = 10.dp), color = Divider)
        SwitchRow(
            title = "Rispondi solo alla mia voce",
            subtitle = if (profile == null) "Registra prima la tua voce" else "Ignora \"Alfred\" e comandi detti da altri",
            checked = settings.verifyActive,
            onChange = { on -> if (profile != null) vm.setSpeakerVerification(on) else startEnroll() },
        )

        if (profile != null) {
            HorizontalDivider(Modifier.padding(vertical = 10.dp), color = Divider)
            Text("Severità voce sui comandi", style = MaterialTheme.typography.bodyLarge)
            Text(
                "Soglia: ${"%.2f".format(cmdThreshold)} (calibrata: ${"%.2f".format(profile.phraseThreshold)}) — " +
                    "controllo principale, basato sulle frasi lunghe" +
                    (if (profile.adaptations > 0) ". L'impronta si è adattata a ${profile.adaptations} comandi veri" else ""),
                style = MaterialTheme.typography.bodySmall, color = TextSecondary,
            )
            Slider(
                value = cmdThreshold,
                onValueChange = { cmdThreshold = it },
                onValueChangeFinished = { vm.setCommandSpeakerThreshold(cmdThreshold) },
                valueRange = 0.2f..0.95f,
                colors = SliderDefaults.colors(thumbColor = Orange, activeTrackColor = Orange),
            )
            Text("Severità voce su \"Alfred\"", style = MaterialTheme.typography.bodyLarge)
            Text(
                "Soglia: ${"%.2f".format(spkThreshold)} (calibrata: ${"%.2f".format(profile.calibratedThreshold)}) — " +
                    "primo filtro veloce; alzala se si attiva con altre voci, abbassala se non riconosce te",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary,
            )
            Slider(
                value = spkThreshold,
                onValueChange = { spkThreshold = it },
                onValueChangeFinished = { vm.setSpeakerThreshold(spkThreshold) },
                valueRange = 0.2f..0.9f,
                colors = SliderDefaults.colors(thumbColor = Orange, activeTrackColor = Orange),
            )
        }

        lastCheck?.let { c ->
            HorizontalDivider(Modifier.padding(vertical = 10.dp), color = Divider)
            Text("Ultimo tentativo", style = MaterialTheme.typography.bodyLarge)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(10.dp).clip(CircleShape).background(if (c.accepted) Online else Danger))
                Spacer(Modifier.width(8.dp))
                Text(
                    buildString {
                        append(if (c.accepted) "Accettato" else "Scartato: ${c.reason}")
                        append(" · parola ${"%.2f".format(c.wordConfidence)}")
                        c.speakerScore?.let { append(" · voce ${"%.2f".format(it)}") }
                    },
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                )
            }
        }
    }

    if (showTest && profile != null) {
        VoiceTestDialog(lastCheck, cmdThreshold) {
            showTest = false
            ListenerController.stopVoiceTest(context)
        }
    }
    if (showDialog) {
        EnrollDialog(
            progress = enroll,
            onCancel = {
                ListenerController.cancelEnrollment(context)
                showDialog = false
            },
            onClose = { showDialog = false },
        )
    }
}

@Composable
private fun EnrollDialog(
    progress: com.alfred.app.voice.EnrollProgress?,
    onCancel: () -> Unit,
    onClose: () -> Unit,
) {
    val finished = progress?.finished == true
    androidx.compose.material3.AlertDialog(
        onDismissRequest = { if (finished) onClose() },
        containerColor = Color.White,
        icon = { Icon(Icons.Outlined.Fingerprint, null, tint = Orange) },
        title = {
            Text(
                when {
                    finished -> "Registrazione voce"
                    progress?.stage == com.alfred.app.voice.EnrollStage.WAKE_WORD -> "Di' \"Alfred\""
                    progress?.stage == com.alfred.app.voice.EnrollStage.VERIFY -> "Di' il comando"
                    else -> "Leggi la frase"
                }
            )
        },
        text = {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                val done = progress?.done ?: 0
                val total = progress?.total ?: (com.alfred.app.voice.AlfredListenerService.ENROLL_PHRASES +
                    com.alfred.app.voice.AlfredListenerService.ENROLL_VERIFY +
                    com.alfred.app.voice.AlfredListenerService.ENROLL_WAKE)
                Text(
                    progress?.message ?: "Preparo il microfono…",
                    style = MaterialTheme.typography.bodyLarge,
                )
                progress?.phrase?.let { phrase ->
                    Spacer(Modifier.height(12.dp))
                    Box(
                        Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(OrangeSoft).padding(16.dp)
                    ) {
                        Text(
                            "“$phrase”",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.SemiBold,
                        )
                    }
                    val secs = progress?.phraseSeconds ?: 0f
                    if (progress?.stage == com.alfred.app.voice.EnrollStage.PHRASES && secs > 0f) {
                        Spacer(Modifier.height(8.dp))
                        androidx.compose.material3.LinearProgressIndicator(
                            progress = { (secs / 2.5f).coerceIn(0f, 1f) },
                            modifier = Modifier.fillMaxWidth(), color = Orange, trackColor = OrangeSoft,
                        )
                        Text(
                            "%.1f s di voce raccolti (servono 2,5 s)".format(secs),
                            style = MaterialTheme.typography.labelSmall, color = TextSecondary,
                        )
                    }
                }
                Spacer(Modifier.height(16.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                    repeat(total) { i ->
                        Box(
                            Modifier.size(12.dp).clip(CircleShape)
                                .background(if (i < done) Orange else OrangeSoft)
                        )
                    }
                }
                if (!finished) {
                    Spacer(Modifier.height(12.dp))
                    Text(
                        if (progress?.stage == com.alfred.app.voice.EnrollStage.WAKE_WORD)
                            "Ripeti \"Alfred\" da solo, con una pausa ogni volta, nel tono che userai di solito."
                        else if (progress?.stage == com.alfred.app.voice.EnrollStage.VERIFY)
                            "Dillo come lo diresti davvero ad Alfred: servono a tarare quanto essere severo con i comandi."
                        else
                            "Leggi con voce naturale, come parli di solito. Le pause vanno bene: i pezzi si sommano. " +
                                "Più voce registri, più il riconoscimento è affidabile. Meglio in un ambiente tranquillo.",
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                    )
                }
            }
        },
        confirmButton = {
            if (finished) androidx.compose.material3.TextButton(onClick = onClose) { Text("OK", color = Orange) }
        },
        dismissButton = {
            if (!finished) androidx.compose.material3.TextButton(onClick = onCancel) { Text("Annulla", color = Orange) }
        },
    )
}

// ---------------------------------------------------------------------------
// Promemoria dei piani + Firebase
// ---------------------------------------------------------------------------

@SuppressLint("InlinedApi")
@Composable
private fun RemindersSection(settings: AppSettings, vm: MainViewModel) {
    val context = LocalContext.current
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    // ricalcola i permessi quando torni dalle impostazioni di sistema
    val resumed by lifecycle.currentStateFlow.collectAsStateWithLifecycle()
    val exact = remember(resumed) { vm.canScheduleExactAlarms() }
    val notificationsOk = remember(resumed) { com.alfred.app.voice.Notifications.canNotify(context) }
    val pushOk = remember { com.alfred.app.push.PushManager.isAvailable(context) }
    val pushStatus by vm.pushStatus.collectAsStateWithLifecycle()

    val notifLauncher = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.RequestPermission()
    ) { }

    Section("Promemoria e notifiche", Icons.Outlined.NotificationsActive) {
        SwitchRow(
            title = "Suggerimenti di Alfred",
            subtitle = "Al massimo 2 al giorno, mai di notte: allenamento saltato, cibi in scadenza, " +
                "orari da spostare. Rispondi \"No grazie\" due volte e quel suggerimento si ferma per un mese",
            checked = settings.proactive,
            onChange = { vm.setProactive(it) },
        )
        SwitchRow(
            title = "Promemoria dei programmi",
            subtitle = "Notifiche per pasti e allenamenti dei programmi confermati",
            checked = settings.remindersEnabled,
            onChange = { vm.setReminders(it, settings.reminderLeadMinutes) },
        )
        if (settings.remindersEnabled) {
            SwitchRow(
                title = "Avvisami se supero le calorie",
                subtitle = "Quando i pasti registrati superano l'obiettivo del giorno (programma o fabbisogno)",
                checked = settings.kcalAlert,
                onChange = { vm.setKcalAlert(it) },
            )
            SwitchRow(
                title = "Chiedimi se ho mangiato",
                subtitle = "Un'ora dopo un pasto del piano non ancora segnato: Sì, Altro (foto) o Salta",
                checked = settings.mealCheck,
                onChange = { vm.setMealCheck(it) },
            )
            Spacer(Modifier.height(10.dp))
            Text("Anticipo", style = MaterialTheme.typography.bodyLarge)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(top = 6.dp)) {
                listOf(0, 5, 10, 15, 30).forEach { m ->
                    androidx.compose.material3.FilterChip(
                        selected = settings.reminderLeadMinutes == m,
                        onClick = { vm.setReminders(true, m) },
                        label = { Text(if (m == 0) "All'ora" else "$m min") },
                        colors = androidx.compose.material3.FilterChipDefaults.filterChipColors(
                            selectedContainerColor = Orange, selectedLabelColor = Color.White,
                        ),
                    )
                }
            }
        }
        HorizontalDivider(Modifier.padding(vertical = 10.dp), color = Divider)

        PermissionRow(
            ok = notificationsOk,
            title = "Permesso notifiche",
            okText = "Concesso",
            koText = "Senza permesso non vedrai i promemoria",
            action = "Consenti",
        ) {
            if (android.os.Build.VERSION.SDK_INT >= 33) notifLauncher.launch(android.Manifest.permission.POST_NOTIFICATIONS)
        }
        PermissionRow(
            ok = exact,
            title = "Sveglie esatte",
            okText = "Promemoria puntuali al minuto",
            koText = "Senza, Android può ritardarli di qualche minuto",
            action = "Consenti",
        ) {
            if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S) runCatching {
                context.startActivity(
                    Intent(android.provider.Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM)
                        .setData(Uri.parse("package:${context.packageName}"))
                )
            }
        }
        PermissionRow(
            ok = pushOk && pushStatus.startsWith("✓"),
            title = "Firebase (push dal server)",
            okText = pushStatus,
            koText = if (!pushOk) "Non configurato: aggiungi app/google-services.json (vedi README)" else pushStatus,
            action = if (pushOk && !pushStatus.startsWith("✓")) "Riprova" else null,
        ) { vm.retryPush() }
    }
}

@Composable
private fun PermissionRow(
    ok: Boolean,
    title: String,
    okText: String,
    koText: String,
    action: String?,
    onAction: () -> Unit,
) {
    Row(Modifier.padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(10.dp).clip(CircleShape).background(if (ok) Online else Orange))
        Spacer(Modifier.width(10.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge)
            Text(if (ok) okText else koText, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        }
        if (!ok && action != null) OutlinedButton(onClick = onAction) { Text(action, color = Orange) }
    }
}

// ---------------------------------------------------------------------------
// Health Connect: passi, battito e sonno per i consigli di Alfred
// ---------------------------------------------------------------------------

@Composable
private fun HealthSection(settings: AppSettings, vm: MainViewModel) {
    val context = LocalContext.current
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    val resumed by lifecycle.currentStateFlow.collectAsStateWithLifecycle()
    val availability = remember(resumed) { com.alfred.app.health.HealthSync.availability(context) }
    var grantedCount by remember { mutableStateOf(0) }
    LaunchedEffect(resumed, settings.shareHealth) {
        grantedCount = com.alfred.app.health.HealthSync.granted(context)
            .count { it in com.alfred.app.health.HealthSync.PERMISSIONS }
    }
    val launcher = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.health.connect.client.PermissionController.createRequestPermissionResultContract()
    ) { granted ->
        grantedCount = granted.count { it in com.alfred.app.health.HealthSync.PERMISSIONS }
        if (grantedCount > 0) vm.setShareHealth(true)
    }
    val total = com.alfred.app.health.HealthSync.PERMISSIONS.size

    Section("Salute (Health Connect)", Icons.Outlined.FavoriteBorder) {
        SwitchRow(
            title = "Dati salute per Alfred",
            subtitle = "Passi, battito e sonno da Health Connect (telefono, smartwatch, il tuo bracciale): ad Alfred " +
                "arriva solo un riepilogo al giorno, per consigli come un allenamento più leggero dopo una notte " +
                "corta. Spegnendo, i dati sul server vengono cancellati",
            checked = settings.shareHealth && grantedCount > 0,
            onChange = { on ->
                when {
                    !on -> vm.setShareHealth(false)
                    availability == com.alfred.app.health.HealthSync.Availability.AVAILABLE ->
                        launcher.launch(com.alfred.app.health.HealthSync.PERMISSIONS)
                    else -> runCatching { context.startActivity(com.alfred.app.health.HealthSync.installIntent()) }
                }
            },
        )
        when {
            availability == com.alfred.app.health.HealthSync.Availability.UNAVAILABLE -> PermissionRow(
                ok = false, title = "Health Connect", okText = "", action = "Installa",
                koText = "Non disponibile su questo telefono: installalo dal Play Store",
            ) { runCatching { context.startActivity(com.alfred.app.health.HealthSync.installIntent()) } }
            availability == com.alfred.app.health.HealthSync.Availability.NEEDS_UPDATE -> PermissionRow(
                ok = false, title = "Health Connect", okText = "", action = "Aggiorna",
                koText = "Va aggiornato per leggere i dati",
            ) { runCatching { context.startActivity(com.alfred.app.health.HealthSync.installIntent()) } }
            settings.shareHealth -> PermissionRow(
                ok = grantedCount == total, title = "Permessi",
                okText = "Tutti i dati concessi ($total)",
                koText = "Concessi $grantedCount su $total: quello che manca Alfred non lo vede",
                action = "Rivedi",
            ) { launcher.launch(com.alfred.app.health.HealthSync.PERMISSIONS) }
        }
    }
}

// ---------------------------------------------------------------------------
// Rubrica: un contatto per volta su richiesta, più i compleanni (contacts/PhoneContacts.kt)
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Sveglie, timer e «Non disturbare» (device/): elenco, silenzioso negli impegni, permessi
// ---------------------------------------------------------------------------

@Composable
private fun DeviceSection(settings: AppSettings, vm: MainViewModel) {
    val context = LocalContext.current
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    val resumed by lifecycle.currentStateFlow.collectAsStateWithLifecycle()
    var tick by remember { mutableIntStateOf(0) }
    val alarms = remember(resumed, tick) { com.alfred.app.device.AlfredAlarms.all(context).sortedBy { it.at } }
    val dndOk = remember(resumed) { com.alfred.app.device.DndControl.granted(context) }
    val fullOk = remember(resumed) { com.alfred.app.device.AlfredAlarms.canFullScreen(context) }
    fun open(action: String, pkg: Boolean = false) = runCatching {
        context.startActivity(android.content.Intent(action).apply {
            if (pkg) data = android.net.Uri.fromParts("package", context.packageName, null)
        })
    }

    Section("Sveglie e silenzioso", Icons.Outlined.Alarm) {
        Text(
            "Chiedi ad Alfred «svegliami alle 7», «timer 10 minuti», «non disturbarmi per un'ora». " +
                "Suonano anche con l'app chiusa.",
            style = MaterialTheme.typography.bodySmall, color = TextSecondary,
        )
        if (alarms.isEmpty()) {
            Text("Nessuna sveglia o timer attivo", style = MaterialTheme.typography.bodyMedium,
                modifier = Modifier.padding(vertical = 6.dp))
        }
        alarms.forEach { a ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(com.alfred.app.device.AlfredAlarms.describe(a), style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.weight(1f))
                TextButton(onClick = { com.alfred.app.device.AlfredAlarms.cancel(context, a.id); tick++ }) {
                    Text("Togli")
                }
            }
        }
        if (!fullOk) PermissionRow(
            ok = false, title = "Sveglia a schermo intero", okText = "", action = "Consenti",
            koText = "Suona lo stesso, ma solo come notifica",
        ) { open(android.provider.Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, pkg = true) }
        SwitchRow(
            title = "Silenzioso durante gli impegni",
            subtitle = "«Non disturbare» si accende all'inizio degli impegni in agenda e si spegne alla fine " +
                "(non quelli di tutto il giorno né quelli segnati «libero»). Non tocca il silenzioso messo da te",
            checked = settings.dndMeetings,
            onChange = { on ->
                vm.setDndMeetings(on)
                if (on && !dndOk) open(android.provider.Settings.ACTION_NOTIFICATION_POLICY_ACCESS_SETTINGS)
            },
        )
        PermissionRow(
            ok = dndOk, title = "Accesso «Non disturbare»", okText = "Concesso", action = if (dndOk) null else "Concedi",
            koText = "Serve per «non disturbarmi» e per il silenzioso negli impegni",
        ) { open(android.provider.Settings.ACTION_NOTIFICATION_POLICY_ACCESS_SETTINGS) }
    }
}

// ---------------------------------------------------------------------------
// Luoghi: quelli che Alfred segue (places/PlaceFences.kt) e i permessi della posizione
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Notifiche delle altre app: pacchi, spese, messaggi con un impegno (notify/, backend app_notifications.py)
// ---------------------------------------------------------------------------

@Composable
private fun AppNotifySection() {
    val context = LocalContext.current
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    val resumed by lifecycle.currentStateFlow.collectAsStateWithLifecycle()
    var tick by remember { mutableStateOf(0) }
    var query by remember { mutableStateOf("") }
    var showAll by remember { mutableStateOf(false) }
    val enabled = remember(resumed) { com.alfred.app.notify.AppNotifyPrefs.listenerEnabled(context) }
    // tutte le app installate (con icona) + quelle viste: letto fuori dal thread dell'interfaccia
    val rows by androidx.compose.runtime.produceState(
        initialValue = emptyList<com.alfred.app.notify.AppNotifyPrefs.AppRow>(), resumed, tick,
    ) {
        value = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            com.alfred.app.notify.AppNotifyPrefs.rows(context)
        }
    }

    Section("Notifiche delle app", Icons.Outlined.NotificationsActive) {
        Text(
            "Scegli tu quali app far leggere ad Alfred. Pacchi: stato delle consegne. Spese: solo importo ed " +
                "esercente, mai il saldo. Messaggi: solo quelli con un giorno o un'ora, per proporti l'evento o il " +
                "promemoria (con la card); il testo non viene salvato. I codici di verifica non escono mai dal telefono.",
            style = MaterialTheme.typography.bodySmall, color = TextSecondary,
        )
        PermissionRow(
            ok = enabled, title = "Accesso alle notifiche", okText = "Concesso",
            koText = "Si dà dalle impostazioni di Android", action = if (enabled) null else "Apri",
        ) {
            runCatching {
                context.startActivity(android.content.Intent(android.provider.Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
                    .addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK))
            }
        }
        androidx.compose.material3.OutlinedTextField(
            value = query, onValueChange = { query = it }, singleLine = true,
            placeholder = { Text("Cerca un'app") },
            modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
        )
        val q = query.trim().lowercase()
        val filtered = if (q.isNotEmpty()) rows.filter { it.label.lowercase().contains(q) || it.pkg.contains(q) }
        else rows.filter { showAll || it.group < 2 }
        val titles = mapOf(0 to "Attive", 1 to "Viste di recente", 2 to "Tutte le altre app")
        var lastGroup = -1
        filtered.forEach { row ->
            if (q.isEmpty() && row.group != lastGroup) {
                lastGroup = row.group
                Text(titles.getValue(row.group), style = MaterialTheme.typography.labelMedium, color = TextSecondary,
                    modifier = Modifier.padding(top = 10.dp, bottom = 2.dp))
            }
            AppCategoryRow(row.pkg, row.label, row.category) { tick++ }
        }
        if (q.isEmpty()) {
            val others = rows.count { it.group == 2 }
            if (others > 0) TextButton(onClick = { showAll = !showAll }) {
                Text(if (showAll) "Nascondi le altre app" else "Mostra tutte le app ($others)", color = Orange)
            }
        } else if (filtered.isEmpty()) {
            Text("Nessuna app trovata.", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        }
    }
}

@Composable
private fun AppCategoryRow(pkg: String, label: String, cat: String, onChanged: () -> Unit) {
    val context = LocalContext.current
    var open by remember(pkg) { mutableStateOf(false) }
    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
        Box {
            TextButton(onClick = { open = true }) {
                Text(com.alfred.app.notify.NotificationRules.label(cat),
                    color = if (cat == com.alfred.app.notify.NotificationRules.IGNORE) TextSecondary else Orange)
            }
            androidx.compose.material3.DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
                com.alfred.app.notify.NotificationRules.CATEGORIES.forEach { c ->
                    androidx.compose.material3.DropdownMenuItem(
                        text = { Text(com.alfred.app.notify.NotificationRules.label(c)) },
                        onClick = {
                            com.alfred.app.notify.AppNotifyPrefs.setCategory(context, pkg, c)
                            open = false
                            onChanged()
                        },
                    )
                }
            }
        }
    }
}

@Composable
private fun PlacesSection() {
    val context = LocalContext.current
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    val resumed by lifecycle.currentStateFlow.collectAsStateWithLifecycle()
    val fences = remember(resumed) { com.alfred.app.places.PlaceFences.all(context) }
    val fine = remember(resumed) { com.alfred.app.places.PlaceFences.fine(context) }
    val always = remember(resumed) { com.alfred.app.places.PlaceFences.background(context) }
    // tornando dalle impostazioni con i permessi dati: i luoghi si registrano subito
    LaunchedEffect(resumed, fine, always) {
        if (fine && always && fences.isNotEmpty()) com.alfred.app.places.PlaceFences.register(context)
    }
    val launcher = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.RequestMultiplePermissions()
    ) { }
    fun appSettings() = runCatching {
        context.startActivity(android.content.Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
            android.net.Uri.fromParts("package", context.packageName, null)))
    }

    Section("Luoghi", Icons.Outlined.Place) {
        Text(
            "Di' ad Alfred «questa è casa mia», «segna questo posto come lavoro» o «la palestra è in via…». " +
                "Saprà quando arrivi o esci: al supermercato ti manda la lista della spesa, e puoi creare regole " +
                "come «quando arrivo a casa ricordami…». Nessuno storico degli spostamenti.",
            style = MaterialTheme.typography.bodySmall, color = TextSecondary,
        )
        if (fences.isEmpty()) {
            Text("Nessun luogo salvato", style = MaterialTheme.typography.bodyMedium,
                modifier = Modifier.padding(vertical = 6.dp))
        }
        fences.forEach { f ->
            Text("• ${f.name} (${f.radius} m)", style = MaterialTheme.typography.bodyMedium,
                modifier = Modifier.padding(vertical = 2.dp))
        }
        PermissionRow(
            ok = fine, title = "Posizione precisa", okText = "Concessa", action = if (fine) null else "Consenti",
            koText = "Serve per segnare un luogo e per gli arrivi",
        ) {
            launcher.launch(arrayOf(android.Manifest.permission.ACCESS_FINE_LOCATION,
                android.Manifest.permission.ACCESS_COARSE_LOCATION))
        }
        PermissionRow(
            ok = always, title = "Posizione «Consenti sempre»", okText = "Concessa",
            action = if (always || !fine) null else "Impostazioni",
            koText = "Per arrivi e partenze ad app chiusa: Autorizzazioni → Posizione → Consenti sempre",
        ) { appSettings() }
    }
}

@Composable
private fun ContactsSection(settings: AppSettings, vm: MainViewModel) {
    val context = LocalContext.current
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    val resumed by lifecycle.currentStateFlow.collectAsStateWithLifecycle()
    val granted = remember(resumed, settings.shareContacts) { com.alfred.app.contacts.PhoneContacts.granted(context) }
    val launcher = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.RequestPermission()
    ) { ok -> if (ok) vm.setShareContacts(true) }

    Section("Rubrica", Icons.Outlined.Contacts) {
        SwitchRow(
            title = "Rubrica per Alfred",
            subtitle = "Quando chiedi «scrivi a Marco» o «chiama la mamma», Alfred cerca solo quel nome nella rubrica " +
                "del telefono (al massimo 5 contatti). La rubrica intera resta qui. Al server vanno anche nome e " +
                "data dei compleanni, per ricordarteli. Spegnendo, i compleanni sul server vengono cancellati",
            checked = settings.shareContacts && granted,
            onChange = { on ->
                when {
                    !on -> vm.setShareContacts(false)
                    granted -> vm.setShareContacts(true)
                    else -> launcher.launch(android.Manifest.permission.READ_CONTACTS)
                }
            },
        )
        if (settings.shareContacts && !granted) PermissionRow(
            ok = false, title = "Permesso Contatti", okText = "", action = "Impostazioni",
            koText = "Negato: Alfred non può leggere la rubrica",
        ) {
            runCatching {
                context.startActivity(android.content.Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    android.net.Uri.fromParts("package", context.packageName, null)))
            }
        }
    }
}

@Composable
private fun ProfileSection(settings: AppSettings, vm: MainViewModel) {
    var weight by rememberSaveable(settings.bodyWeightKg) {
        mutableStateOf(settings.bodyWeightKg?.let { if (it % 1f == 0f) it.toInt().toString() else it.toString() } ?: "")
    }
    val parsed = weight.replace(',', '.').toFloatOrNull()
    var name by rememberSaveable(settings.userName) { mutableStateOf(settings.userName) }
    Section("Profilo", Icons.Outlined.MonitorWeight) {
        Text("Come ti chiami?", style = MaterialTheme.typography.bodyLarge)
        Text(
            "Alfred ti saluta così: \"${com.alfred.app.voice.AlfredTts.greeting(name, settings.addressAs)}\"",
            style = MaterialTheme.typography.bodySmall, color = TextSecondary,
        )
        Spacer(Modifier.height(8.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(
                value = name,
                onValueChange = { name = it.take(30) },
                label = { Text("Nome") },
                singleLine = true,
                keyboardOptions = KeyboardOptions(capitalization = androidx.compose.ui.text.input.KeyboardCapitalization.Words),
                colors = fieldColors(),
                modifier = Modifier.weight(1f),
            )
            Spacer(Modifier.width(8.dp))
            Button(
                onClick = { vm.setUserName(name) },
                enabled = name.trim() != settings.userName,
                colors = ButtonDefaults.buttonColors(containerColor = Orange),
                shape = RoundedCornerShape(12.dp),
            ) { Text("Salva") }
        }
        HorizontalDivider(Modifier.padding(vertical = 12.dp), color = Divider)
        Text(
            "Serve al personal trainer per calcolare le calorie bruciate (MET × peso × tempo).",
            style = MaterialTheme.typography.bodySmall, color = TextSecondary,
        )
        Spacer(Modifier.height(8.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(
                value = weight,
                onValueChange = { weight = it.filter { c -> c.isDigit() || c == ',' || c == '.' }.take(5) },
                label = { Text("Peso (kg)") },
                singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                colors = fieldColors(),
                modifier = Modifier.weight(1f),
            )
            Spacer(Modifier.width(8.dp))
            Button(
                onClick = { vm.setBodyWeight(parsed) },
                enabled = parsed != settings.bodyWeightKg && (parsed == null || parsed in 30f..250f),
                colors = ButtonDefaults.buttonColors(containerColor = Orange),
                shape = RoundedCornerShape(12.dp),
            ) { Text("Salva") }
        }
    }
}

/** Prova dal vivo: parli, vedi il punteggio rispetto alla soglia. Non esegue comandi. */
@Composable
private fun VoiceTestDialog(check: com.alfred.app.voice.VoiceCheck?, threshold: Float, onClose: () -> Unit) {
    androidx.compose.material3.AlertDialog(
        onDismissRequest = onClose,
        containerColor = Color.White,
        icon = { Icon(Icons.Outlined.RecordVoiceOver, null, tint = Orange) },
        title = { Text("Prova il riconoscimento") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("Di' una frase di almeno un secondo, come un comando vero. Nessun comando viene eseguito.")
                val score = check?.speakerScore
                if (check == null || check.reason.startsWith("prova").not() && score == null) {
                    Text(check?.reason ?: "In ascolto…", color = TextSecondary)
                } else if (score != null) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(14.dp).clip(CircleShape).background(if (check.accepted) Online else Danger))
                        Spacer(Modifier.width(8.dp))
                        Text(
                            if (check.accepted) "Sei tu ✓" else "Non riconosciuto",
                            style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold,
                        )
                    }
                    androidx.compose.material3.LinearProgressIndicator(
                        progress = { score.coerceIn(0f, 1f) },
                        modifier = Modifier.fillMaxWidth().height(8.dp),
                        color = if (check.accepted) Online else Danger, trackColor = OrangeSoft,
                    )
                    Text(
                        "Punteggio ${"%.2f".format(score)} · soglia ${"%.2f".format(threshold)}" +
                            if (!check.reason.startsWith("prova")) " · ${check.reason}" else "",
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                    )
                }
                Text(
                    "Fai provare anche un'altra persona: deve risultare \"Non riconosciuto\". " +
                        "Se respinge te, abbassa un po' la severità dei comandi; se accetta altri, alzala.",
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                )
            }
        },
        confirmButton = { androidx.compose.material3.TextButton(onClick = onClose) { Text("Fine", color = Orange) } },
    )
}

/** Saluto, scelta della voce (con anteprima), velocità e tono. */
/** Voci del server (backend tts.VOICES): Chirp 3 HD italiane. */
private val CLOUD_VOICES = listOf(
    "it-IT-Chirp3-HD-Charon" to "Charon (uomo)", "it-IT-Chirp3-HD-Orus" to "Orus (uomo)",
    "it-IT-Chirp3-HD-Iapetus" to "Iapetus (uomo)", "it-IT-Chirp3-HD-Fenrir" to "Fenrir (uomo)",
    "it-IT-Chirp3-HD-Kore" to "Kore (donna)", "it-IT-Chirp3-HD-Aoede" to "Aoede (donna)",
    "it-IT-Chirp3-HD-Leda" to "Leda (donna)",
)

@OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
private fun AlfredVoiceSection(settings: AppSettings, vm: MainViewModel) {
    val context = LocalContext.current
    // istanza TTS dedicata all'anteprima: elenca le voci installate e le fa ascoltare
    val preview = remember { com.alfred.app.voice.AlfredTts(context) }
    DisposableEffect(Unit) { onDispose { preview.shutdown() } }
    val ready by preview.ready.collectAsStateWithLifecycle()
    val voices = remember(ready) { if (ready) preview.italianVoices() else emptyList() }

    var selected by rememberSaveable(settings.ttsVoice) { mutableStateOf(settings.ttsVoice) }
    var rate by rememberSaveable(settings.ttsRate) { mutableFloatStateOf(settings.ttsRate) }
    var pitch by rememberSaveable(settings.ttsPitch) { mutableFloatStateOf(settings.ttsPitch) }
    val greetingText = com.alfred.app.voice.AlfredTts.greeting(settings.userName, settings.addressAs)

    fun play(voice: String?) {
        preview.configure(voice, rate, pitch)
        preview.configureCloud(false, settings.serverUrl, settings.authToken, null)     // voci del telefono
        preview.speak(greetingText, flush = true)
    }
    fun playCloud(voice: String?) {
        preview.configure(selected, rate, pitch)
        preview.configureCloud(true, settings.serverUrl, settings.authToken, voice)
        preview.speak(greetingText, flush = true)
    }
    fun save() = vm.setTtsVoice(selected, rate, pitch)

    Section("Voce di Alfred", Icons.Outlined.RecordVoiceOver) {
        SwitchRow(
            title = "Saluto quando lo chiami",
            subtitle = if (settings.greetingEnabled) "Dice \"$greetingText\" e poi ti ascolta" else "Solo un beep, poi ti ascolta",
            checked = settings.greetingEnabled,
            onChange = { vm.setGreeting(it) },
        )
        SwitchRow(
            title = "Voce naturale",
            subtitle = if (settings.cloudTts) "Voce di Google generata dal tuo server, frase per frase: comincia a parlare " +
                "appena è pronta la prima. Senza rete usa la voce del telefono qui sotto."
                else "Solo la voce del telefono",
            checked = settings.cloudTts,
            onChange = { vm.setCloudTts(it, settings.cloudVoice) },
        )
        if (settings.cloudTts) {
            androidx.compose.foundation.layout.FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                CLOUD_VOICES.forEach { (name, label) ->
                    androidx.compose.material3.FilterChip(
                        selected = (settings.cloudVoice ?: CLOUD_VOICES[0].first) == name,
                        onClick = { vm.setCloudTts(true, name); playCloud(name) },
                        label = { Text(label) },
                        colors = androidx.compose.material3.FilterChipDefaults.filterChipColors(selectedContainerColor = OrangeSoft),
                    )
                }
            }
            Text("Tocca una voce per sentirla.", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        }
        Text("Come ti chiama", style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 6.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("signore" to "Signore", "signora" to "Signora", "nome" to "Per nome").forEach { (key, label) ->
                androidx.compose.material3.FilterChip(
                    selected = settings.addressAs == key, onClick = { vm.setAddressAs(key) },
                    label = { Text(label) },
                    colors = androidx.compose.material3.FilterChipDefaults.filterChipColors(selectedContainerColor = OrangeSoft),
                )
            }
        }
        SwitchRow(
            title = "Conversazione continua",
            subtitle = if (settings.followUp) "Dopo la risposta resta in ascolto qualche secondo: puoi continuare senza ridire \"Alfred\". \"Grazie\" o \"basta così\" per chiudere."
                else "Dopo ogni risposta devi ridire \"Alfred\"",
            checked = settings.followUp,
            onChange = { vm.setFollowUp(it) },
        )
        SwitchRow(
            title = "Interrompi Alfred mentre parla",
            subtitle = if (settings.bargeIn) "Mentre Alfred parla di' \"Alfred\" per fargli una domanda nuova, o \"stop\" per " +
                "farlo tacere. Con le cuffie o a volume medio funziona meglio; se scatta da solo, spegnilo."
                else "Mentre Alfred parla il microfono è in pausa",
            checked = settings.bargeIn,
            onChange = { vm.setBargeIn(it) },
        )
        SwitchRow(
            title = "Trascrizione precisa",
            subtitle = if (settings.cloudStt) "Dopo \"Alfred\" il comando viene trascritto sul tuo server (Whisper di Groq): " +
                "capisce molto meglio l'italiano. Senza rete usa il riconoscimento del telefono."
                else "Solo il riconoscimento del telefono (Vosk): funziona senza rete ma sbaglia più parole",
            checked = settings.cloudStt,
            onChange = { vm.setCloudStt(it) },
        )
        HorizontalDivider(Modifier.padding(vertical = 10.dp), color = Divider)

        Text("Voce", style = MaterialTheme.typography.bodyLarge)
        Text("Tocca ▶ per ascoltarla, poi selezionala.", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        Spacer(Modifier.height(4.dp))
        VoiceRow(label = "Predefinita del sistema", badge = null, checked = selected == null,
            onSelect = { selected = null; save() }, onPlay = { play(null) })
        when {
            !ready -> Row(Modifier.padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                androidx.compose.material3.CircularProgressIndicator(color = Orange, modifier = Modifier.size(18.dp), strokeWidth = 2.dp)
                Spacer(Modifier.width(8.dp))
                Text("Carico le voci…", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            }
            voices.isEmpty() -> Text(
                "Nessuna voce italiana installata oltre a quella predefinita.",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary,
            )
            else -> voices.forEach { v ->
                VoiceRow(
                    label = v.label,
                    badge = listOfNotNull(if (v.offline) "sul telefono" else "online", if (v.highQuality) "alta qualità" else null)
                        .joinToString(" · "),
                    checked = selected == v.name,
                    onSelect = { selected = v.name; save() },
                    onPlay = { play(v.name) },
                )
            }
        }
        // voce salvata non più installata
        if (selected != null && ready && voices.none { it.name == selected }) Text(
            "La voce scelta non è più installata: uso quella predefinita.",
            style = MaterialTheme.typography.bodySmall, color = Danger,
        )
        TextButton(onClick = {
            runCatching {
                context.startActivity(
                    Intent(android.speech.tts.TextToSpeech.Engine.ACTION_INSTALL_TTS_DATA).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                )
            }
        }) { Text("Scarica altre voci", color = Orange) }

        HorizontalDivider(Modifier.padding(vertical = 10.dp), color = Divider)
        Text("Velocità: ${"%.1f".format(rate)}×", style = MaterialTheme.typography.bodyLarge)
        Slider(
            value = rate, onValueChange = { rate = it }, onValueChangeFinished = { save(); play(selected) },
            valueRange = 0.6f..1.6f,
            colors = SliderDefaults.colors(thumbColor = Orange, activeTrackColor = Orange),
        )
        Text("Tono: ${"%.1f".format(pitch)}", style = MaterialTheme.typography.bodyLarge)
        Slider(
            value = pitch, onValueChange = { pitch = it }, onValueChangeFinished = { save(); play(selected) },
            valueRange = 0.7f..1.4f,
            colors = SliderDefaults.colors(thumbColor = Orange, activeTrackColor = Orange),
        )
        TextButton(onClick = { rate = 1f; pitch = 1f; save() }) { Text("Ripristina velocità e tono", color = TextSecondary) }
    }
}

@Composable
private fun VoiceRow(label: String, badge: String?, checked: Boolean, onSelect: () -> Unit, onPlay: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp))
            .background(if (checked) OrangeSoft else Color.Transparent)
            .clickable(onClick = onSelect).padding(vertical = 2.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        androidx.compose.material3.RadioButton(
            selected = checked, onClick = onSelect,
            colors = androidx.compose.material3.RadioButtonDefaults.colors(selectedColor = Orange),
        )
        Column(Modifier.weight(1f)) {
            Text(label, style = MaterialTheme.typography.bodyLarge, fontWeight = if (checked) FontWeight.SemiBold else FontWeight.Normal)
            badge?.let { Text(it, style = MaterialTheme.typography.labelSmall, color = TextSecondary) }
        }
        IconButton(onClick = onPlay) {
            Icon(Icons.Outlined.PlayCircle, contentDescription = "Ascolta $label", tint = Orange)
        }
    }
}

// ---------------------------------------------------------------------------
// Sicurezza: blocco con PIN e biometria
// ---------------------------------------------------------------------------

private enum class PendingAction { DISABLE, CHANGE_PIN, ENABLE_BIO }

@Composable
private fun SecuritySection(settings: AppSettings) {
    val context = LocalContext.current
    val lock = remember { context.container.appLock }
    val config by lock.config.collectAsStateWithLifecycle()
    var setup by remember { mutableStateOf(false) }
    var verifyFor by remember { mutableStateOf<PendingAction?>(null) }
    var bioLevelToEnable by remember { mutableStateOf(com.alfred.app.security.BioLevel.STRONG) }

    // stato dei sensori, riletto quando si torna dalle impostazioni del telefono (es. dopo aver registrato un'impronta)
    var sensorsKey by remember { mutableIntStateOf(0) }
    androidx.lifecycle.compose.LifecycleEventEffect(androidx.lifecycle.Lifecycle.Event.ON_RESUME) { sensorsKey++ }
    val strong = remember(sensorsKey) {
        com.alfred.app.security.BiometricAuth.status(context, com.alfred.app.security.BioLevel.STRONG)
    }
    val weak = remember(sensorsKey) {
        com.alfred.app.security.BiometricAuth.status(context, com.alfred.app.security.BioLevel.WEAK)
    }
    val ready = com.alfred.app.security.BioStatus.READY
    val anyReady = strong == ready || weak == ready
    // il volto 2D esiste come opzione separata solo se il telefono ha biometria debole oltre (o al posto) di quella forte
    val defaultLevel = if (strong == ready) com.alfred.app.security.BioLevel.STRONG else com.alfred.app.security.BioLevel.WEAK

    fun enableBiometric(level: com.alfred.app.security.BioLevel) {
        com.alfred.app.security.BiometricAuth.enroll(
            context, level, "Attiva lo sblocco biometrico", "Appoggia il dito o guarda lo schermo",
        ) { outcome ->
            when (outcome) {
                com.alfred.app.security.BioOutcome.Success -> lock.setBiometric(true, level)
                is com.alfred.app.security.BioOutcome.Error ->
                    android.widget.Toast.makeText(context, outcome.message, android.widget.Toast.LENGTH_LONG).show()
                else -> Unit
            }
        }
    }

    Section("Sicurezza", Icons.Outlined.Lock) {
        SwitchRow(
            title = "Blocca Alfred con PIN",
            subtitle = if (config.enabled) "Attivo: PIN di ${config.pinLength} cifre" else "Chiede PIN o biometria per aprire l'app",
            checked = config.enabled,
            onChange = { on -> if (on) setup = true else verifyFor = PendingAction.DISABLE },
        )
        if (config.enabled) {
            HorizontalDivider(Modifier.padding(vertical = 10.dp), color = Divider)
            SwitchRow(
                title = "Sblocco con impronta o volto",
                subtitle = when {
                    config.bioInvalidated -> "Disattivato: le impronte o i volti del telefono sono cambiati. Riattivalo se sei stato tu."
                    config.biometric && config.bioLevel == com.alfred.app.security.BioLevel.STRONG ->
                        "Attivo con sensore sicuro, legato al chip di sicurezza del telefono. Il PIN serve almeno ogni 72 ore."
                    config.biometric -> "Attivo, anche con il volto. Il PIN serve almeno ogni 72 ore."
                    strong == com.alfred.app.security.BioStatus.NO_HARDWARE && weak == com.alfred.app.security.BioStatus.NO_HARDWARE ->
                        "Questo telefono non ha sensori biometrici"
                    !anyReady && (strong == com.alfred.app.security.BioStatus.NONE_ENROLLED || weak == com.alfred.app.security.BioStatus.NONE_ENROLLED) ->
                        "Nessuna impronta o volto registrato nel telefono"
                    !anyReady -> "Sensore non disponibile (aggiornamento di sicurezza mancante o sensore occupato)"
                    else -> "Più rapido del PIN, che resta come alternativa"
                },
                checked = config.biometric && anyReady,
                onChange = { on ->
                    if (!on) lock.setBiometric(false)
                    else if (anyReady) { bioLevelToEnable = defaultLevel; verifyFor = PendingAction.ENABLE_BIO }
                },
            )
            if (!anyReady && (strong == com.alfred.app.security.BioStatus.NONE_ENROLLED || weak == com.alfred.app.security.BioStatus.NONE_ENROLLED)) {
                OutlinedButton(
                    onClick = {
                        runCatching { context.startActivity(com.alfred.app.security.BiometricAuth.enrollIntent(com.alfred.app.security.BioLevel.STRONG)) }
                            .onFailure { context.startActivity(android.content.Intent(android.provider.Settings.ACTION_SETTINGS)) }
                    },
                    modifier = Modifier.padding(top = 6.dp),
                ) { Text("Registra un'impronta nel telefono", color = Orange) }
            }
            // scelta del livello: solo se il telefono offre anche lo sblocco con il volto 2D
            if (weak == ready && (config.biometric || anyReady)) {
                Text("Sensori accettati", style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 10.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(top = 6.dp)) {
                    listOfNotNull(
                        (com.alfred.app.security.BioLevel.STRONG to "Solo impronta (più sicuro)").takeIf { strong == ready },
                        com.alfred.app.security.BioLevel.WEAK to "Anche il volto",
                    ).forEach { (level, label) ->
                        androidx.compose.material3.FilterChip(
                            selected = config.biometric && config.bioLevel == level,
                            onClick = {
                                if (!(config.biometric && config.bioLevel == level)) {
                                    bioLevelToEnable = level; verifyFor = PendingAction.ENABLE_BIO
                                }
                            },
                            label = { Text(label) },
                            colors = androidx.compose.material3.FilterChipDefaults.filterChipColors(
                                selectedContainerColor = Orange, selectedLabelColor = Color.White,
                            ),
                        )
                    }
                }
                if (config.biometric && config.bioLevel == com.alfred.app.security.BioLevel.WEAK) {
                    Text(
                        "Lo sblocco con il volto della fotocamera frontale può essere ingannato più facilmente di un'impronta.",
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary, modifier = Modifier.padding(top = 4.dp),
                    )
                }
            }
            HorizontalDivider(Modifier.padding(vertical = 10.dp), color = Divider)
            Text("Blocca quando esci dall'app", style = MaterialTheme.typography.bodyLarge)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(top = 6.dp)) {
                listOf(0 to "Subito", 60 to "1 min", 300 to "5 min", 900 to "15 min").forEach { (sec, label) ->
                    androidx.compose.material3.FilterChip(
                        selected = config.timeoutSec == sec, onClick = { lock.setTimeout(sec) }, label = { Text(label) },
                        colors = androidx.compose.material3.FilterChipDefaults.filterChipColors(
                            selectedContainerColor = Orange, selectedLabelColor = Color.White,
                        ),
                    )
                }
            }
            HorizontalDivider(Modifier.padding(vertical = 10.dp), color = Divider)
            SwitchRow(
                title = "Nascondi nelle app recenti",
                subtitle = "Anteprima oscurata e niente screenshot dell'app",
                checked = config.hideInRecents,
                onChange = { lock.setHideInRecents(it) },
            )
            HorizontalDivider(Modifier.padding(vertical = 10.dp), color = Divider)
            Text(
                if (settings.verifyActive) "Con l'app bloccata \"Alfred\" risponde solo alla tua voce registrata."
                else "Con l'app bloccata i comandi vocali sono ignorati: attiva \"Rispondi solo alla mia voce\" per usarli anche da bloccata.",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary,
            )
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { verifyFor = PendingAction.CHANGE_PIN }) { Text("Cambia PIN", color = Orange) }
                OutlinedButton(onClick = { lock.lockNow() }) { Text("Blocca ora", color = Orange) }
            }
        }
    }

    if (setup) com.alfred.app.ui.security.PinSetupDialog(onDismiss = { setup = false }) { pin ->
        lock.setPin(pin)
        setup = false
    }
    verifyFor?.let { action ->
        com.alfred.app.ui.security.VerifyDialog(
            lock = lock,
            reason = when (action) {
                PendingAction.DISABLE -> "per disattivare il blocco"
                PendingAction.CHANGE_PIN -> "per cambiare il PIN"
                PendingAction.ENABLE_BIO -> "per attivare lo sblocco biometrico"
            },
            onDismiss = { verifyFor = null },
            onVerified = {
                verifyFor = null
                when (action) {
                    PendingAction.DISABLE -> lock.disable()
                    PendingAction.CHANGE_PIN -> setup = true
                    PendingAction.ENABLE_BIO -> enableBiometric(bioLevelToEnable)
                }
            },
        )
    }
}

// ---------------------------------------------------------------------------
// Account Google (Agenda e Comunicazioni)
// ---------------------------------------------------------------------------

@Composable
private fun GoogleSection(vm: MainViewModel) {
    val status by vm.google.collectAsStateWithLifecycle()
    val connection by vm.connection.collectAsStateWithLifecycle()
    val online = connection == com.alfred.app.net.ConnectionState.CONNECTED
    var confirmDisconnect by remember { mutableStateOf(false) }
    // al ritorno dal browser dopo il consenso, chiedi lo stato aggiornato
    androidx.lifecycle.compose.LifecycleEventEffect(androidx.lifecycle.Lifecycle.Event.ON_RESUME) {
        if (online) vm.refreshGoogleStatus()
    }
    Section("Account Google", Icons.Outlined.Event) {
        val s = status
        Text(
            when {
                !online -> "Collegati al server per gestire l'account Google."
                s == null -> "Controllo lo stato…"
                !s.configured -> "Il server non è ancora configurato per Google (vedi README del backend)."
                s.connected -> "Collegato: ${s.email ?: "account Google"}"
                else -> "Collega Google per far gestire ad Alfred il tuo calendario (Agenda) e la posta Gmail " +
                    "(Comunicazioni). Eventi ed email partono solo dopo la tua conferma."
            },
            style = MaterialTheme.typography.bodyMedium,
        )
        if (s?.connected == true) {
            Text(
                "Google Drive: backup " + (if (s.driveBackup) "✓" else "✗") +
                    " · lettura documenti (Alfred › Biblioteca, Da analizzare) " + (if (s.drive) "✓" else "✗"),
                style = MaterialTheme.typography.bodySmall,
                color = if (s.drive && s.driveBackup) TextSecondary else Danger,
                modifier = Modifier.padding(top = 4.dp),
            )
            if (!s.drive) Text(
                "Per far leggere ad Alfred i documenti su Drive tocca Ricollega e accetta la lettura di Google Drive. " +
                    "Le cartelle le crea Alfred se gli dici «crea le cartelle su Drive».",
                style = MaterialTheme.typography.bodySmall, color = TextSecondary,
            )
        }
        if (s?.connected == true && (!s.calendar || !s.gmail)) {
            Text(
                "Permessi mancanti: " + listOfNotNull("calendario".takeIf { !s.calendar }, "posta".takeIf { !s.gmail })
                    .joinToString(" e ") + ". Ricollega e spunta tutti i permessi.",
                style = MaterialTheme.typography.bodySmall, color = Danger, modifier = Modifier.padding(top = 4.dp),
            )
        }
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (s?.configured == true) {
                Button(
                    onClick = { vm.connectGoogle() }, enabled = online,
                    colors = ButtonDefaults.buttonColors(containerColor = Orange), shape = RoundedCornerShape(12.dp),
                ) { Text(if (s.connected) "Ricollega" else "Collega Google") }
                if (s.connected) OutlinedButton(onClick = { confirmDisconnect = true }, enabled = online) {
                    Text("Scollega", color = Danger)
                }
            }
        }
        Text(
            "Si apre il browser: scegli l'account e accetta. Google può mostrare \"app non verificata\" " +
                "(è la tua app personale): tocca Avanzate → Vai ad Alfred.",
            style = MaterialTheme.typography.bodySmall, color = TextSecondary, modifier = Modifier.padding(top = 8.dp),
        )
    }
    if (confirmDisconnect) androidx.compose.material3.AlertDialog(
        onDismissRequest = { confirmDisconnect = false },
        containerColor = Color.White,
        title = { Text("Scollego Google?") },
        text = { Text("Alfred non vedrà più calendario e posta, e l'accesso viene revocato anche presso Google.") },
        confirmButton = {
            TextButton(onClick = { vm.disconnectGoogle(); confirmDisconnect = false }) { Text("Scollega", color = Danger) }
        },
        dismissButton = { TextButton(onClick = { confirmDisconnect = false }) { Text("Annulla", color = TextSecondary) } },
    )
}

// ---------------------------------------------------------------------------
// Briefing del mattino e della sera
// ---------------------------------------------------------------------------

@Composable
private fun BriefingSection(settings: AppSettings, vm: MainViewModel) {
    var editing by remember { mutableStateOf<String?>(null) } // "morning" | "evening"
    fun save(m: Boolean = settings.briefingMorning, mt: String = settings.briefingMorningTime,
             e: Boolean = settings.briefingEvening, et: String = settings.briefingEveningTime) = vm.setBriefing(m, mt, e, et)

    Section("Briefing", Icons.Outlined.WbSunny) {
        Text(
            "Un riepilogo in chat con notifica: meteo, impegni, email da gestire e il programma del giorno. " +
                "Puoi anche chiedere \"Alfred, com'è la giornata?\".",
            style = MaterialTheme.typography.bodySmall, color = TextSecondary,
        )
        Spacer(Modifier.height(8.dp))
        BriefingRow("Al mattino", settings.briefingMorning, settings.briefingMorningTime,
            onToggle = { save(m = it) }, onPickTime = { editing = "morning" })
        HorizontalDivider(Modifier.padding(vertical = 8.dp), color = Divider)
        BriefingRow("Alla sera", settings.briefingEvening, settings.briefingEveningTime,
            onToggle = { save(e = it) }, onPickTime = { editing = "evening" })
        HorizontalDivider(Modifier.padding(vertical = 8.dp), color = Divider)
        // posizione: meteo di dove sei, non della città cercata nel concierge
        val context = androidx.compose.ui.platform.LocalContext.current
        val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
        val resumed by lifecycle.currentStateFlow.collectAsStateWithLifecycle()
        val granted = remember(resumed) { com.alfred.app.location.LocationHelper.hasPermission(context) }
        val here by vm.here.collectAsStateWithLifecycle()
        val launcher = androidx.activity.compose.rememberLauncherForActivityResult(
            androidx.activity.result.contract.ActivityResultContracts.RequestMultiplePermissions()
        ) { res -> if (res.values.any { it }) vm.setShareLocation(true) }
        SwitchRow(
            title = "Usa la mia posizione",
            subtitle = when {
                !settings.shareLocation -> "Spenta: meteo della città del tuo profilo"
                !granted -> "Manca il permesso della posizione"
                here?.city != null -> "Meteo e \"qui vicino\" da ${here?.city} (solo la zona, ~100 m)"
                else -> "Meteo del briefing e \"qui vicino\" da dove sei (solo la zona, ~100 m)"
            },
            checked = settings.shareLocation,
            onChange = { on ->
                if (on && !granted) launcher.launch(arrayOf(android.Manifest.permission.ACCESS_COARSE_LOCATION))
                vm.setShareLocation(on)
            },
        )
        if (settings.shareLocation && !granted) TextButton(
            onClick = { launcher.launch(arrayOf(android.Manifest.permission.ACCESS_COARSE_LOCATION)) },
        ) { Text("Concedi il permesso", color = Orange) }
    }
    editing?.let { slot ->
        val current = if (slot == "morning") settings.briefingMorningTime else settings.briefingEveningTime
        BriefingTimeDialog(
            initial = current,
            onDismiss = { editing = null },
            onPick = { t ->
                if (slot == "morning") save(mt = t) else save(et = t)
                editing = null
            },
        )
    }
}

@Composable
private fun BriefingRow(label: String, enabled: Boolean, time: String, onToggle: (Boolean) -> Unit, onPickTime: () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.weight(1f)) {
            Text(label, style = MaterialTheme.typography.bodyLarge)
            TextButton(onClick = onPickTime, enabled = enabled, contentPadding = PaddingValues(0.dp)) {
                Text("Alle $time · cambia", color = if (enabled) Orange else TextSecondary)
            }
        }
        androidx.compose.material3.Switch(
            checked = enabled, onCheckedChange = onToggle,
            colors = androidx.compose.material3.SwitchDefaults.colors(checkedTrackColor = Orange),
        )
    }
}

@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
private fun BriefingTimeDialog(initial: String, onDismiss: () -> Unit, onPick: (String) -> Unit) {
    val (h, m) = initial.split(":").map { it.toIntOrNull() ?: 0 }.let { (it.getOrElse(0) { 7 }) to (it.getOrElse(1) { 30 }) }
    val state = androidx.compose.material3.rememberTimePickerState(initialHour = h, initialMinute = m, is24Hour = true)
    androidx.compose.material3.AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = Color.White,
        title = { Text("Orario del briefing") },
        text = { androidx.compose.material3.TimePicker(state = state) },
        confirmButton = {
            TextButton(onClick = { onPick("%02d:%02d".format(state.hour, state.minute)) }) { Text("OK", color = Orange) }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Annulla", color = TextSecondary) } },
    )
}


/** Consumi dei modelli AI: quanto costa Alfred, per agente e per modello, con la proiezione al mese. */
/** Autonomia: cosa Alfred può fare da solo, cosa ha fatto (con Annulla), regole «quando… allora…», lezioni. */
@Composable
private fun AutonomySection(vm: MainViewModel) {
    val data by vm.autonomy.collectAsStateWithLifecycle()
    val note by vm.autonomyNote.collectAsStateWithLifecycle()
    val connection by vm.connection.collectAsStateWithLifecycle()
    val online = connection == com.alfred.app.net.ConnectionState.CONNECTED
    LaunchedEffect(online) { if (online) vm.requestAutonomy() }
    val fmt = remember { java.text.SimpleDateFormat("dd/MM HH:mm", java.util.Locale.ITALY) }
    Section("Autonomia", Icons.Outlined.AutoMode) {
        val d = data
        if (!online || d == null) {
            Text(if (online) "Carico…" else "Collegati al server.", color = TextSecondary)
            return@Section
        }
        note?.let {
            Text(it, color = Orange, style = MaterialTheme.typography.bodySmall)
            LaunchedEffect(it) { kotlinx.coroutines.delay(4000); vm.clearAutonomyNote() }
        }
        Text("Cosa faccio da solo", fontWeight = FontWeight.SemiBold)
        if (d.rules.isEmpty()) Text("Niente: ti chiedo sempre conferma. Puoi dirmi per esempio «d'ora in poi " +
            "gli eventi in calendario creali da solo».", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        d.rules.forEach { r ->
            Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(r.label.replaceFirstChar { it.uppercase() }, fontWeight = FontWeight.Medium)
                    Text(r.description, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                }
                Switch(checked = r.enabled, onCheckedChange = { vm.autonomyRule(r.id, enabled = it) },
                    colors = SwitchDefaults.colors(checkedTrackColor = Orange))
                TextButton(onClick = { vm.autonomyRule(r.id, delete = true) }) { Text("Revoca") }
            }
        }
        Text("Cancellazioni, pagamenti e prenotazioni chiedono sempre la tua conferma.",
            style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        Spacer(Modifier.height(12.dp))
        Text("Regole «quando… allora…»", fontWeight = FontWeight.SemiBold)
        if (d.triggers.isEmpty()) Text("Nessuna. Prova: «quando mi scrive la scuola avvisami» o «ogni lunedì alle 7 " +
            "ricordami il vetro».", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        d.triggers.forEach { t ->
            Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(t.name, fontWeight = FontWeight.Medium)
                    Text(t.description + (if (t.firedCount > 0) " · partita ${t.firedCount} volte" else ""),
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                }
                Switch(checked = t.enabled, onCheckedChange = { vm.triggerUpdate(t.id, enabled = it) },
                    colors = SwitchDefaults.colors(checkedTrackColor = Orange))
                TextButton(onClick = { vm.triggerUpdate(t.id, delete = true) }) { Text("Elimina") }
            }
        }
        Spacer(Modifier.height(12.dp))
        Text("Registro (30 giorni)", fontWeight = FontWeight.SemiBold)
        if (d.log.isEmpty()) Text("Nessuna azione ancora.", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        val src = mapOf("auto" to "da solo", "confermata" to "confermata da te", "regola" to "da una regola")
        d.log.take(30).forEach { e ->
            Row(Modifier.fillMaxWidth().padding(vertical = 3.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(e.title, maxLines = 1, style = MaterialTheme.typography.bodyMedium,
                        color = if (e.undone) TextSecondary else Color.Unspecified)
                    Text("${fmt.format(java.util.Date(e.ts))} · ${src[e.source] ?: e.source}" +
                        (if (e.status != "done") " · ${e.status}" else "") + (if (e.undone) " · annullata" else ""),
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                }
                if (e.canUndo) TextButton(onClick = { vm.autonomyUndo(e.id) }) { Text("Annulla") }
            }
        }
        d.routines?.let { r ->
            Spacer(Modifier.height(12.dp))
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Abitudini notate", fontWeight = FontWeight.SemiBold)
                    Text("Quello che chiedi sempre allo stesso modo diventa una regola proposta (con la card). " +
                        "Spento: Alfred dimentica anche quello che aveva annotato.",
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                }
                Switch(checked = r.on, onCheckedChange = { vm.routineUpdate(it) })
            }
            r.recent.take(5).forEach { item ->
                val st = when (item.status) { "accepted" -> "accettata"; "rejected" -> "scartata"; else -> "proposta" }
                Text("• ${item.text} ($st)", style = MaterialTheme.typography.bodySmall)
            }
        }
        d.lessons?.let { lessons ->
            Spacer(Modifier.height(12.dp))
            Text("Revisione notturna", fontWeight = FontWeight.SemiBold)
            d.review?.let { Text(it.text.lines().drop(1).joinToString("\n").ifBlank { it.text },
                style = MaterialTheme.typography.bodySmall, color = TextSecondary) }
            if (lessons.isEmpty()) Text("Nessuna lezione.", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            lessons.forEach { l ->
                Row(Modifier.fillMaxWidth().padding(vertical = 3.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("${l.label}${if (l.status == "proposed") " · da approvare" else ""}",
                            fontWeight = FontWeight.Medium, style = MaterialTheme.typography.bodySmall)
                        Text(l.text, style = MaterialTheme.typography.bodySmall)
                    }
                    if (l.status == "proposed") {
                        TextButton(onClick = { vm.lessonUpdate(l.id, "approve") }) { Text("Approva", color = Orange) }
                        TextButton(onClick = { vm.lessonUpdate(l.id, "reject") }) { Text("Scarta", color = TextSecondary) }
                    } else {
                        TextButton(onClick = { vm.lessonUpdate(l.id, "forget") }) { Text("Togli") }
                    }
                }
            }
            if (lessons.any { it.status == "proposed" }) Text("Puoi decidere qui, dalle card in chat, oppure " +
                "chiedimi «approva la lezione n° …».", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        }
    }
}

/** Pulizia del telefono: doppioni, foto simili, video grandi, download vecchi (PhoneCleanupScreen.kt). */
@Composable
private fun UpdateSection(settings: AppSettings, vm: MainViewModel) {
    val st by vm.update.collectAsStateWithLifecycle()
    val context = androidx.compose.ui.platform.LocalContext.current
    Section("Aggiornamenti", Icons.Outlined.SystemUpdate) {
        Text("Versione ${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})", style = MaterialTheme.typography.bodyMedium)
        val line = when (val s = st) {
            com.alfred.app.data.AppUpdater.State.Idle -> null
            com.alfred.app.data.AppUpdater.State.Checking -> "Controllo…"
            com.alfred.app.data.AppUpdater.State.UpToDate -> "È l'ultima versione."
            is com.alfred.app.data.AppUpdater.State.Downloading -> "Scarico la versione ${s.rel.versionName}: ${s.percent}%"
            is com.alfred.app.data.AppUpdater.State.Ready ->
                "Versione ${s.rel.versionName} pronta: si installa appena esci dall'app." +
                    (s.rel.notes.takeIf { it.isNotBlank() }?.let { "\n$it" } ?: "")
            is com.alfred.app.data.AppUpdater.State.Installing -> "Installo la versione ${s.rel.versionName}…"
            is com.alfred.app.data.AppUpdater.State.NeedsPermission ->
                "Per aggiornarsi, Alfred deve poter installare app: concedi il permesso e poi tocca Installa ora."
            is com.alfred.app.data.AppUpdater.State.Available -> "C'è la versione ${s.rel.versionName}." +
                (s.rel.notes.takeIf { it.isNotBlank() }?.let { "\n$it" } ?: "")
            is com.alfred.app.data.AppUpdater.State.WaitingWifi -> "C'è la versione ${s.rel.versionName} " +
                "(${s.rel.size / 1_000_000} MB): la scarico appena sei in Wi-Fi, oppure tocca Installa ora."
            is com.alfred.app.data.AppUpdater.State.Failed -> "Aggiornamento non riuscito: ${s.message}"
        }
        line?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = TextSecondary) }
        SwitchRow(
            title = "Aggiorna automaticamente",
            subtitle = if (settings.autoUpdate) "Dopo ogni rilascio la versione nuova si scarica e si installa da sola, " +
                "quando non stai usando l'app" else "Ti dico solo quando c'è una versione nuova",
            checked = settings.autoUpdate,
            onChange = { vm.setAutoUpdate(it) },
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = { vm.checkUpdate() }) { Text("Cerca aggiornamenti") }
            when (st) {
                is com.alfred.app.data.AppUpdater.State.NeedsPermission -> Button(
                    onClick = { context.startActivity(com.alfred.app.data.AppUpdater.permissionIntent(context)) },
                    colors = ButtonDefaults.buttonColors(containerColor = Orange)) { Text("Concedi permesso") }
                is com.alfred.app.data.AppUpdater.State.Ready, is com.alfred.app.data.AppUpdater.State.Available,
                is com.alfred.app.data.AppUpdater.State.WaitingWifi ->
                    Button(onClick = { vm.installUpdate() },
                        colors = ButtonDefaults.buttonColors(containerColor = Orange)) { Text("Installa ora") }
                else -> {}
            }
        }
        if (st is com.alfred.app.data.AppUpdater.State.NeedsPermission)
            TextButton(onClick = { vm.installUpdate() }) { Text("Installa ora", color = Orange) }
    }
}

@Composable
private fun CleanupSection() {
    var open by remember { mutableStateOf(false) }
    Section("Pulizia del telefono", Icons.Outlined.CleaningServices) {
        Text("Cerca doppioni, foto quasi uguali, video grandi e download vecchi. Scegli tu cosa togliere: va nel " +
            "cestino del telefono per 30 giorni.", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        Spacer(Modifier.height(8.dp))
        Button(onClick = { open = true }, colors = ButtonDefaults.buttonColors(containerColor = Orange)) {
            Text("Apri la pulizia")
        }
    }
    if (open) PhoneCleanupPanel(onClose = { open = false })
}

@Composable
private fun UsageSection(vm: MainViewModel) {
    val usage by vm.usage.collectAsStateWithLifecycle()
    val connection by vm.connection.collectAsStateWithLifecycle()
    val online = connection == com.alfred.app.net.ConnectionState.CONNECTED
    var days by remember { mutableStateOf(30) }
    var onlyMe by remember { mutableStateOf(false) }
    LaunchedEffect(days, onlyMe, online) { if (online) vm.requestUsage(days, onlyMe) }
    Section("Consumi AI", Icons.Outlined.Insights) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf(1 to "Oggi", 7 to "7 giorni", 30 to "30 giorni").forEach { (d, l) ->
                androidx.compose.material3.FilterChip(selected = days == d, onClick = { days = d },
                    label = { Text(l) },
                    colors = androidx.compose.material3.FilterChipDefaults.filterChipColors(
                        selectedContainerColor = OrangeSoft))
            }
            androidx.compose.material3.FilterChip(selected = onlyMe, onClick = { onlyMe = !onlyMe },
                label = { Text("Solo io") },
                colors = androidx.compose.material3.FilterChipDefaults.filterChipColors(
                    selectedContainerColor = OrangeSoft))
        }
        Spacer(Modifier.height(10.dp))
        val u = usage
        when {
            !online -> Text("Collegati al server per vedere i consumi.", color = TextSecondary)
            u == null -> Text("Carico…", color = TextSecondary)
            u.calls == 0 -> Text("Nessun consumo registrato in questo periodo: il contatore parte dall'aggiornamento " +
                "del server.", color = TextSecondary, style = MaterialTheme.typography.bodySmall)
            else -> {
                Row(verticalAlignment = Alignment.Bottom) {
                    Text(money(u.total), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
                    Spacer(Modifier.width(10.dp))
                    Text("≈ ${money(u.perMonth)} al mese", color = TextSecondary,
                        modifier = Modifier.padding(bottom = 4.dp))
                }
                Text("${u.calls} chiamate · ${tok(u.tokensIn)} token in ingresso · ${tok(u.tokensOut)} in uscita" +
                    (if (u.gpuSeconds > 0) " · ${"%.0f".format(u.gpuSeconds / 60)} min di GPU" else ""),
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                Spacer(Modifier.height(12.dp))
                Text("Per agente", fontWeight = FontWeight.SemiBold)
                val maxCost = u.byAgent.maxOfOrNull { it.cost }?.takeIf { it > 0 } ?: 1.0
                u.byAgent.take(10).forEach { a -> UsageBar(a.label ?: a.agent ?: "?", a.cost, a.cost / maxCost, a.calls) }
                Spacer(Modifier.height(10.dp))
                Text("Per modello", fontWeight = FontWeight.SemiBold)
                u.byProvider.forEach { p ->
                    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp)) {
                        Text((if (p.provider == "locale") "GPU nostra · " else "Groq · ") + (p.model ?: ""),
                            Modifier.weight(1f), style = MaterialTheme.typography.bodySmall, maxLines = 1)
                        Text(money(p.cost), style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                    }
                }
                if (u.byUser.size > 1) {
                    Spacer(Modifier.height(10.dp))
                    Text("Per persona", fontWeight = FontWeight.SemiBold)
                    u.byUser.forEach { p ->
                        Row(Modifier.fillMaxWidth().padding(vertical = 2.dp)) {
                            Text(p.user_id?.substringAfterLast('/') ?: "?", Modifier.weight(1f),
                                style = MaterialTheme.typography.bodySmall)
                            Text(money(p.cost), style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
                if (u.unknownPrices.isNotEmpty()) Text("Prezzo stimato per: ${u.unknownPrices.joinToString()}",
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                Spacer(Modifier.height(6.dp))
                Text(u.note, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            }
        }
    }
}

@Composable
private fun UsageBar(label: String, cost: Double, frac: Double, calls: Int) {
    Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
        Row(Modifier.fillMaxWidth()) {
            Text(label, Modifier.weight(1f), style = MaterialTheme.typography.bodySmall, maxLines = 1)
            Text("${money(cost)} · $calls", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        }
        Box(Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(3.dp)).background(OrangeSoft)) {
            Box(Modifier.fillMaxWidth(frac.toFloat().coerceIn(0.02f, 1f)).height(6.dp)
                .clip(RoundedCornerShape(3.dp)).background(Orange))
        }
    }
}

private fun money(v: Double) = when {
    v >= 1 -> String.format(java.util.Locale.ITALIAN, "%.2f $", v)
    v >= 0.01 -> String.format(java.util.Locale.ITALIAN, "%.3f $", v)
    else -> String.format(java.util.Locale.ITALIAN, "%.4f $", v)
}

private fun tok(n: Long) = when {
    n >= 1_000_000 -> String.format(java.util.Locale.ITALIAN, "%.1f M", n / 1e6)
    n >= 1_000 -> "${n / 1000} k"
    else -> "$n"
}

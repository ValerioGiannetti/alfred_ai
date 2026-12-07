package com.alfred.app.ui.security

import android.app.ActivityManager
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Backspace
import androidx.compose.material.icons.outlined.Fingerprint
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.security.AppLockManager
import com.alfred.app.security.BioOutcome
import com.alfred.app.security.BioStatus
import com.alfred.app.security.BiometricAuth
import com.alfred.app.security.AppLockManager.PinResult
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

// ---------------------------------------------------------------------------
// Schermata di blocco
// ---------------------------------------------------------------------------

@Composable
fun LockScreen(lock: AppLockManager) {
    val context = LocalContext.current
    val config by lock.config.collectAsStateWithLifecycle()
    val promptToken by lock.promptToken.collectAsStateWithLifecycle()
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    var showForgot by remember { mutableStateOf(false) }
    var bioMessage by remember { mutableStateOf<String?>(null) }
    var prompted by remember { mutableIntStateOf(-1) }

    val blockReason = lock.biometricBlockReason()
    val bioReady = config.biometric && blockReason == null &&
        BiometricAuth.status(context, config.bioLevel) == BioStatus.READY

    fun askBiometric() {
        bioMessage = null
        BiometricAuth.unlock(context, config.bioLevel, "Sblocca Alfred", null) { outcome ->
            when (outcome) {
                BioOutcome.Success -> lock.onBiometricSuccess()
                BioOutcome.Cancelled -> Unit
                BioOutcome.Invalidated -> lock.onBiometricInvalidated()
                is BioOutcome.Error -> bioMessage = outcome.message
            }
        }
    }

    // propone la biometria una volta per blocco / ritorno in primo piano, ad app visibile
    LaunchedEffect(promptToken, bioReady) {
        if (!bioReady || prompted == promptToken || lock.lockoutSecondsLeft() > 0) return@LaunchedEffect
        lifecycle.currentStateFlow.first { it.isAtLeast(Lifecycle.State.RESUMED) }
        prompted = promptToken
        askBiometric()
    }

    Box(
        Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(Orange, OrangeDark)))
            .statusBarsPadding().navigationBarsPadding(),
    ) {
        PinEntry(
            title = "Alfred è bloccato",
            subtitle = when {
                bioMessage != null -> bioMessage!!
                bioReady -> "Usa impronta o volto, oppure il PIN"
                config.bioInvalidated || (config.biometric && blockReason != null) -> blockReason ?: "Inserisci il PIN"
                else -> "Inserisci il PIN"
            },
            pinLength = config.pinLength,
            light = true,
            onBiometric = if (bioReady) ({ askBiometric() }) else null,
            onSubmit = { lock.tryPin(it) },
            modifier = Modifier.align(Alignment.Center),
        )
        TextButton(onClick = { showForgot = true }, modifier = Modifier.align(Alignment.BottomCenter).padding(16.dp)) {
            Text("PIN dimenticato?", color = Color.White.copy(alpha = 0.85f))
        }
    }

    if (showForgot) AlertDialog(
        onDismissRequest = { showForgot = false },
        containerColor = Color.White,
        title = { Text("PIN dimenticato") },
        text = {
            Text(
                "Per sicurezza il PIN non si può recuperare. L'unico modo è cancellare i dati di Alfred " +
                    "su questo telefono (impostazioni, voce registrata, storico). I piani e le chat sul server restano."
            )
        },
        confirmButton = {
            TextButton(onClick = {
                context.getSystemService(ActivityManager::class.java).clearApplicationUserData()
            }) { Text("Cancella i dati", color = Danger) }
        },
        dismissButton = { TextButton(onClick = { showForgot = false }) { Text("Annulla", color = TextSecondary) } },
    )
}

/**
 * Tastierino PIN riutilizzabile. `onSubmit` riceve il PIN completo e restituisce l'esito;
 * gestisce errori, tentativi rimasti e attesa dopo troppi errori.
 */
@Composable
fun PinEntry(
    title: String,
    subtitle: String,
    pinLength: Int,
    light: Boolean,
    onSubmit: (String) -> PinResult,
    modifier: Modifier = Modifier,
    onBiometric: (() -> Unit)? = null,
) {
    var pin by remember { mutableStateOf("") }
    var message by remember { mutableStateOf<String?>(null) }
    var lockout by remember { mutableIntStateOf(0) }
    val shake = remember { Animatable(0f) }
    val scope = rememberCoroutineScope()
    val fg = if (light) Color.White else MaterialTheme.colorScheme.onSurface
    val sub = if (light) Color.White.copy(alpha = 0.85f) else TextSecondary

    LaunchedEffect(lockout > 0) {
        while (lockout > 0) { delay(1000); lockout-- }
        if (message?.startsWith("Troppi") == true) message = null
    }

    fun press(d: Char) {
        if (lockout > 0 || pin.length >= pinLength) return
        pin += d
        if (pin.length == pinLength) {
            when (val r = onSubmit(pin)) {
                PinResult.Ok -> message = null
                is PinResult.Wrong -> {
                    message = "PIN errato · ancora ${r.attemptsLeft} tentativi"
                    scope.launch { repeat(3) { shake.animateTo(14f, tween(45)); shake.animateTo(-14f, tween(45)) }; shake.animateTo(0f) }
                }
                is PinResult.LockedOut -> {
                    lockout = r.secondsLeft
                    message = "Troppi tentativi"
                }
            }
            pin = ""
        }
    }

    Column(modifier.padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            Modifier.size(64.dp).clip(CircleShape).background(if (light) Color.White.copy(alpha = 0.2f) else OrangeSoft),
            contentAlignment = Alignment.Center,
        ) { Icon(Icons.Outlined.Lock, null, tint = if (light) Color.White else Orange, modifier = Modifier.size(32.dp)) }
        Spacer(Modifier.height(16.dp))
        Text(title, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold, color = fg)
        Text(subtitle, color = sub)
        Spacer(Modifier.height(24.dp))

        // pallini del PIN
        Row(Modifier.offset(x = shake.value.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) {
            repeat(pinLength) { i ->
                Box(
                    Modifier.size(16.dp).clip(CircleShape)
                        .background(if (i < pin.length) fg else Color.Transparent)
                        .border(2.dp, fg, CircleShape)
                )
            }
        }
        Spacer(Modifier.height(12.dp))
        Text(
            when {
                lockout > 0 -> "Troppi tentativi: riprova tra ${lockout / 60}:${"%02d".format(lockout % 60)}"
                else -> message ?: " "
            },
            color = if (light) Color.White else Danger, fontWeight = FontWeight.SemiBold,
        )
        Spacer(Modifier.height(20.dp))

        val keys = listOf("123", "456", "789")
        keys.forEach { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(20.dp)) { row.forEach { d -> PinKey(d.toString(), fg, lockout == 0) { press(d) } } }
            Spacer(Modifier.height(14.dp))
        }
        Row(horizontalArrangement = Arrangement.spacedBy(20.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(72.dp), contentAlignment = Alignment.Center) {
                if (onBiometric != null) IconButton(onClick = onBiometric, enabled = lockout == 0) {
                    Icon(Icons.Outlined.Fingerprint, "Sblocco biometrico", tint = fg, modifier = Modifier.size(36.dp))
                }
            }
            PinKey("0", fg, lockout == 0) { press('0') }
            Box(Modifier.size(72.dp), contentAlignment = Alignment.Center) {
                IconButton(onClick = { pin = pin.dropLast(1) }) {
                    Icon(Icons.AutoMirrored.Outlined.Backspace, "Cancella", tint = fg)
                }
            }
        }
    }
}

@Composable
private fun PinKey(label: String, color: Color, enabled: Boolean, onClick: () -> Unit) {
    Box(
        Modifier.size(72.dp).clip(CircleShape).background(color.copy(alpha = 0.12f))
            .clickable(enabled = enabled, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) { Text(label, fontSize = 28.sp, fontWeight = FontWeight.Medium, color = color.copy(alpha = if (enabled) 1f else 0.4f)) }
}

// ---------------------------------------------------------------------------
// Scelta del PIN e verifica prima delle modifiche di sicurezza
// ---------------------------------------------------------------------------

/** PIN banali che non si accettano. */
private fun isWeak(pin: String): Boolean {
    if (pin.toSet().size == 1) return true                                    // 0000, 1111
    val d = pin.map { it - '0' }
    val asc = d.zipWithNext().all { (a, b) -> b == (a + 1) % 10 }
    val desc = d.zipWithNext().all { (a, b) -> b == (a + 9) % 10 }
    return asc || desc                                                         // 1234, 4321, 7890
}

@Composable
fun PinSetupDialog(onDismiss: () -> Unit, onDone: (String) -> Unit) {
    var length by remember { mutableIntStateOf(6) }
    var first by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var round by remember { mutableIntStateOf(0) } // ricrea il tastierino tra i passaggi

    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Column(
            Modifier.fillMaxSize().background(Color.White).statusBarsPadding().navigationBarsPadding(),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Row(Modifier.fillMaxWidth().padding(8.dp)) {
                TextButton(onClick = onDismiss) { Text("Annulla", color = TextSecondary) }
            }
            if (first == null) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf(4, 6).forEach { n ->
                        FilterChip(
                            selected = length == n, onClick = { length = n; round++ },
                            label = { Text("$n cifre") },
                            colors = FilterChipDefaults.filterChipColors(selectedContainerColor = Orange, selectedLabelColor = Color.White),
                        )
                    }
                }
            }
            key(round) {
                PinEntry(
                    title = if (first == null) "Scegli un PIN" else "Ripeti il PIN",
                    subtitle = error ?: if (first == null) "Evita date di nascita e sequenze" else "Per conferma",
                    pinLength = length,
                    light = false,
                    onSubmit = { pin ->
                        val f = first
                        when {
                            f == null && isWeak(pin) -> { error = "PIN troppo facile, scegline un altro"; round++ }
                            f == null -> { first = pin; error = null; round++ }
                            f == pin -> onDone(pin)
                            else -> { first = null; error = "I PIN non coincidono, ricomincia"; round++ }
                        }
                        PinResult.Ok
                    },
                )
            }
        }
    }
}

/**
 * Chiede il PIN prima di cambiare le impostazioni di sicurezza (disattivare il blocco, cambiare PIN,
 * attivare la biometria). Volutamente niente biometria qui: chi riesce ad appoggiare il tuo dito sul
 * telefono non deve poter togliere il blocco o cambiare il PIN.
 */
@Composable
fun VerifyDialog(lock: AppLockManager, reason: String, onDismiss: () -> Unit, onVerified: () -> Unit) {
    val config by lock.config.collectAsStateWithLifecycle()
    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Column(
            Modifier.fillMaxSize().background(Color.White).statusBarsPadding().navigationBarsPadding(),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Row(Modifier.fillMaxWidth().padding(8.dp)) {
                TextButton(onClick = onDismiss) { Text("Annulla", color = TextSecondary) }
            }
            PinEntry(
                title = "Inserisci il PIN",
                subtitle = reason,
                pinLength = config.pinLength,
                light = false,
                onSubmit = { pin -> lock.verifyPin(pin).also { if (it is PinResult.Ok) onVerified() } },
            )
        }
    }
}

package com.alfred.app.security

import android.content.Context
import android.os.SystemClock
import android.util.Base64
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlin.math.min

/**
 * Blocco dell'app con PIN (obbligatorio, è anche il ripiego) e biometria (impronta/volto, opzionale).
 *
 *  - Biometria: vedi [BiometricAuth]. Il PIN serve comunque almeno ogni 72 ore e dopo che le biometrie
 *    del telefono cambiano (nuova impronta o volto registrato).
 *  - L'app parte bloccata e si riblocca quando resta in background oltre `timeoutSec`.
 *  - Dopo 5 PIN errati: attesa di 30 s, che raddoppia a ogni ulteriore errore (max 15 min).
 *    Tentativi e attesa sono salvati: chiudere e riaprire l'app non li azzera.
 */
class AppLockManager(context: Context) {

    private val appContext = context.applicationContext
    private val prefs = context.applicationContext.getSharedPreferences("alfred_lock", Context.MODE_PRIVATE)

    data class Config(
        val enabled: Boolean,
        val biometric: Boolean,
        val bioLevel: BioLevel,
        /** La biometria è stata disattivata perché le impronte/volti del telefono sono cambiati. */
        val bioInvalidated: Boolean,
        /** 0 = subito appena esci dall'app. */
        val timeoutSec: Int,
        val hideInRecents: Boolean,
        val pinLength: Int,
    )

    private val _config = MutableStateFlow(readConfig())
    val config: StateFlow<Config> = _config.asStateFlow()

    private val _locked = MutableStateFlow(_config.value.enabled)
    val locked: StateFlow<Boolean> = _locked.asStateFlow()

    /** Cambia a ogni nuovo blocco e a ogni ritorno in primo piano da bloccata: la schermata di blocco
     *  propone la biometria una volta per ciascun valore (niente richieste a raffica dopo "Usa il PIN"). */
    private val _promptToken = MutableStateFlow(0)
    val promptToken: StateFlow<Int> = _promptToken.asStateFlow()

    private var backgroundSince: Long? = null

    val isLocked: Boolean get() = _config.value.enabled && _locked.value

    // ---------------- ciclo di vita ----------------

    fun onAppBackground() {
        backgroundSince = SystemClock.elapsedRealtime()
        if (_config.value.enabled && _config.value.timeoutSec == 0) setLocked()
    }

    fun onAppForeground() {
        val since = backgroundSince ?: return
        backgroundSince = null
        val c = _config.value
        if (c.enabled && SystemClock.elapsedRealtime() - since >= c.timeoutSec * 1000L) setLocked()
        else if (isLocked) _promptToken.value++ // era già bloccata: ripropone la biometria al rientro
    }

    fun lockNow() {
        if (_config.value.enabled) setLocked()
    }

    private fun setLocked() {
        if (!_locked.value) {
            _locked.value = true
            _promptToken.value++
        }
    }

    // ---------------- sblocco ----------------

    sealed interface PinResult {
        data object Ok : PinResult
        data class Wrong(val attemptsLeft: Int) : PinResult
        data class LockedOut(val secondsLeft: Int) : PinResult
    }

    /** Secondi di attesa rimasti (0 = si può provare). Basato sull'orologio di sistema: sopravvive ai riavvii. */
    fun lockoutSecondsLeft(): Int {
        val until = prefs.getLong(K_LOCKOUT_UNTIL, 0L)
        return ((until - System.currentTimeMillis()) / 1000).toInt().coerceAtLeast(0)
    }

    @Synchronized
    fun tryPin(pin: String): PinResult {
        lockoutSecondsLeft().takeIf { it > 0 }?.let { return PinResult.LockedOut(it) }
        if (checkPin(pin)) {
            prefs.edit().putInt(K_FAILS, 0).putLong(K_LOCKOUT_UNTIL, 0L)
                .putLong(K_LAST_PIN, System.currentTimeMillis()).apply()
            _locked.value = false
            return PinResult.Ok
        }
        val fails = prefs.getInt(K_FAILS, 0) + 1
        val edit = prefs.edit().putInt(K_FAILS, fails)
        return if (fails >= FREE_ATTEMPTS) {
            val wait = min(BASE_LOCKOUT_SEC shl (fails - FREE_ATTEMPTS).coerceAtMost(5), MAX_LOCKOUT_SEC)
            edit.putLong(K_LOCKOUT_UNTIL, System.currentTimeMillis() + wait * 1000L).apply()
            PinResult.LockedOut(wait)
        } else {
            edit.apply()
            PinResult.Wrong(FREE_ATTEMPTS - fails)
        }
    }

    /** Perché la biometria non si può usare adesso (null = si può). */
    fun biometricBlockReason(): String? {
        val c = _config.value
        return when {
            c.bioInvalidated -> "Le impronte o i volti del telefono sono cambiati: inserisci il PIN e " +
                "riattiva lo sblocco biometrico nelle impostazioni"
            !c.biometric -> "Sblocco biometrico non attivo"
            System.currentTimeMillis() - prefs.getLong(K_LAST_PIN, 0L) > PIN_MAX_AGE_MS ->
                "Per sicurezza, almeno ogni 72 ore serve il PIN"
            else -> null
        }
    }

    /** Sblocco riuscito con la biometria (per STRONG: verificato anche dalla chiave del Keystore). */
    fun onBiometricSuccess() {
        if (biometricBlockReason() != null) return
        prefs.edit().putInt(K_FAILS, 0).putLong(K_LOCKOUT_UNTIL, 0L).apply()
        _locked.value = false
    }

    /** Il sistema ha invalidato la chiave: nuove impronte/volti nel telefono. */
    fun onBiometricInvalidated() {
        BiometricAuth.clear(appContext)
        prefs.edit().putBoolean(K_BIO, false).putBoolean(K_BIO_INVALID, true).apply()
        refresh()
    }

    /** Verifica senza sbloccare (es. per cambiare impostazioni di sicurezza). Rispetta il blocco tentativi. */
    fun verifyPin(pin: String): PinResult {
        val wasLocked = _locked.value
        val r = tryPin(pin)
        if (r is PinResult.Ok) _locked.value = wasLocked // verifica e basta: lo stato di blocco non cambia
        return r
    }

    private fun checkPin(pin: String): Boolean {
        val salt = prefs.getString(K_SALT, null)?.let { Base64.decode(it, Base64.NO_WRAP) } ?: return false
        val hash = prefs.getString(K_HASH, null)?.let { Base64.decode(it, Base64.NO_WRAP) } ?: return false
        val algo = prefs.getString(K_ALGO, "pbkdf2") ?: "pbkdf2"
        return PinHasher.verify(pin, salt, algo, hash)
    }

    // ---------------- configurazione ----------------

    /** Imposta (o cambia) il PIN e attiva il blocco. */
    fun setPin(pin: String) {
        require(pin.length in 4..8 && pin.all(Char::isDigit)) { "PIN di 4-8 cifre" }
        val salt = PinHasher.newSalt()
        val (algo, hash) = PinHasher.hash(pin, salt)
        prefs.edit()
            .putString(K_SALT, Base64.encodeToString(salt, Base64.NO_WRAP))
            .putString(K_HASH, Base64.encodeToString(hash, Base64.NO_WRAP))
            .putString(K_ALGO, algo)
            .putInt(K_PIN_LEN, pin.length)
            .putBoolean(K_ENABLED, true)
            .putInt(K_FAILS, 0).putLong(K_LOCKOUT_UNTIL, 0L)
            .putLong(K_LAST_PIN, System.currentTimeMillis())
            .apply()
        refresh()
        _locked.value = false // chi ha appena scelto il PIN è già dentro
    }

    fun disable() {
        prefs.edit().clear().apply()
        PinHasher.deleteKey()
        BiometricAuth.clear(appContext)
        refresh()
        _locked.value = false
    }

    /** Da chiamare solo dopo [BiometricAuth.enroll] riuscito (attivazione) o per disattivare. */
    fun setBiometric(enabled: Boolean, level: BioLevel = _config.value.bioLevel) {
        if (!enabled) BiometricAuth.clear(appContext)
        prefs.edit().putBoolean(K_BIO, enabled).putString(K_BIO_LEVEL, level.name)
            .putBoolean(K_BIO_INVALID, false).apply()
        refresh()
    }
    fun setTimeout(sec: Int) { prefs.edit().putInt(K_TIMEOUT, sec.coerceIn(0, 3600)).apply(); refresh() }
    fun setHideInRecents(hide: Boolean) { prefs.edit().putBoolean(K_HIDE, hide).apply(); refresh() }

    private fun refresh() { _config.value = readConfig() }

    private fun readConfig() = Config(
        enabled = prefs.getBoolean(K_ENABLED, false) && prefs.contains(K_HASH),
        biometric = prefs.getBoolean(K_BIO, false),
        bioLevel = BioLevel.of(prefs.getString(K_BIO_LEVEL, null)),
        bioInvalidated = prefs.getBoolean(K_BIO_INVALID, false),
        timeoutSec = prefs.getInt(K_TIMEOUT, 60),
        hideInRecents = prefs.getBoolean(K_HIDE, true),
        pinLength = prefs.getInt(K_PIN_LEN, 4),
    )

    companion object {
        private const val K_ENABLED = "enabled"
        private const val K_BIO = "biometric"
        private const val K_BIO_LEVEL = "biometric_level"
        private const val K_BIO_INVALID = "biometric_invalidated"
        private const val K_LAST_PIN = "last_pin_at"
        private const val K_TIMEOUT = "timeout_sec"
        private const val K_HIDE = "hide_recents"
        private const val K_SALT = "salt"
        private const val K_HASH = "hash"
        private const val K_ALGO = "algo"
        private const val K_PIN_LEN = "pin_len"
        private const val K_FAILS = "fails"
        private const val K_LOCKOUT_UNTIL = "lockout_until"

        const val FREE_ATTEMPTS = 5
        private const val BASE_LOCKOUT_SEC = 30
        private const val MAX_LOCKOUT_SEC = 900
        /** Come Android: senza il PIN da 72 ore la biometria non basta. */
        const val PIN_MAX_AGE_MS = 72L * 3600 * 1000
    }
}

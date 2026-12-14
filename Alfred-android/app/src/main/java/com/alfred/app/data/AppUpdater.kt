package com.alfred.app.data

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.util.Log
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.ProcessLifecycleOwner
import com.alfred.app.AlfredApp
import com.alfred.app.BuildConfig
import com.alfred.app.ui.components.ModelFiles
import com.alfred.app.voice.Notifications
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

/**
 * Aggiornamento automatico dell'app dal server di Alfred (docs/AGGIORNAMENTI.md).
 *
 * 1. [check]: chiede al server `/app/android/latest.json`; se il versionCode è più alto di quello installato
 *    scarica l'APK (file temporaneo `.part`, poi controllo dell'impronta SHA-256 del manifest);
 * 2. se l'app è in primo piano aspetta che vada in background (non la chiude mentre la usi), poi installa;
 * 3. installa con [PackageInstaller]: da Android 12 senza tocchi (USER_ACTION_NOT_REQUIRED), dopo il primo
 *    aggiornamento fatto dall'app stessa; altrimenti Android chiede "Installa" ([UpdateReceiver]);
 * 4. appena installato, BootReceiver mostra "Alfred aggiornato: tocca per riattivare l'ascolto"; alla riapertura
 *    si cancella l'APK scaricato.
 *
 * Parte: all'apertura dell'app (al massimo ogni 30 minuti), quando il server annuncia una versione (`app.update`
 * sul WebSocket o push di soli dati) e dal pulsante "Cerca aggiornamenti" nelle Impostazioni.
 */
class AppUpdater(
    private val context: Context,
    private val settings: SettingsRepository,
    private val scope: CoroutineScope,
) {
    @Serializable
    data class Release(
        val versionCode: Int,
        val versionName: String = "",
        val sha256: String,
        val size: Long,
        val notes: String = "",
    )

    sealed interface State {
        data object Idle : State
        data object Checking : State
        data object UpToDate : State
        data class Downloading(val rel: Release, val percent: Int) : State
        /** Scaricato: si installa appena l'app va in background (o subito, dal pulsante). */
        data class Ready(val rel: Release) : State
        data class Installing(val rel: Release) : State
        /** Manca il permesso "Installa app sconosciute" per Alfred. */
        data class NeedsPermission(val rel: Release) : State
        /** Aggiornamento automatico spento: c'è una versione nuova da installare a mano. */
        data class Available(val rel: Release) : State
        /** Versione nuova, ma si è su rete a consumo: si scarica appena c'è il Wi-Fi (o a mano). */
        data class WaitingWifi(val rel: Release) : State
        data class Failed(val message: String) : State
    }

    private val _state = MutableStateFlow<State>(State.Idle)
    val state: StateFlow<State> = _state

    private val lock = Mutex()
    private var lastCheck = 0L
    private val http = OkHttpClient.Builder().callTimeout(10, TimeUnit.MINUTES).build()
    private val dir get() = File(context.cacheDir, "aggiornamento").apply { mkdirs() }
    private val prefs get() = context.getSharedPreferences("aggiornamento", Context.MODE_PRIVATE)

    val installedName: String get() = BuildConfig.VERSION_NAME
    val installedCode: Int get() = BuildConfig.VERSION_CODE

    /** All'avvio: se l'app è appena stata aggiornata lo dice, e fa pulizia dell'APK scaricato. */
    fun onStartup() {
        val seen = prefs.getInt("versione_vista", 0)
        if (seen in 1 until installedCode) {
            // la notifica «Alfred aggiornato» la manda BootReceiver appena installato (MY_PACKAGE_REPLACED)
            dir.listFiles()?.forEach { it.delete() }
        }
        if (seen != installedCode) prefs.edit().putInt("versione_vista", installedCode).apply()
    }

    /** Controlla se c'è una versione nuova. [manual] = dal pulsante: ignora l'intervallo e l'interruttore. */
    fun check(manual: Boolean = false) {
        scope.launch(Dispatchers.IO) {
            lock.withLock {
                val now = System.currentTimeMillis()
                if (!manual && now - lastCheck < 30 * 60_000L) return@withLock
                lastCheck = now
                runCatching { doCheck(manual) }.onFailure {
                    Log.w(TAG, "Aggiornamento non riuscito", it)
                    _state.value = State.Failed(it.message ?: it.javaClass.simpleName)
                }
            }
        }
    }

    /** Il server ha annunciato una versione: si controlla subito, senza aspettare l'intervallo. */
    fun onAnnounced() {
        lastCheck = 0L
        check()
    }

    private suspend fun doCheck(manual: Boolean) {
        val s = settings.settings.first()
        val base = ModelFiles.base(s.serverUrl) ?: return
        if (s.authToken.isEmpty()) return
        _state.value = State.Checking
        val rel = http.newCall(Request.Builder().url("$base/app/android/latest.json")
            .header("Authorization", "Bearer ${s.authToken}").build()).execute().use { r ->
            if (r.code == 404) null
            else if (!r.isSuccessful) error("server: HTTP ${r.code}")
            else com.alfred.app.net.AlfredJson.decodeFromString(Release.serializer(), r.body!!.string())
        }
        if (rel == null || rel.versionCode <= installedCode) {
            _state.value = State.UpToDate
            return
        }
        if (!s.autoUpdate && !manual) {
            _state.value = State.Available(rel)
            return
        }
        if (!manual && metered()) {          // automatico: solo in Wi-Fi (a mano si può anche con i dati)
            _state.value = State.WaitingWifi(rel)
            watchWifi()
            return
        }
        val apk = download(base, s.authToken, rel)
        _state.value = State.Ready(rel)
        if (manual || !inForeground()) install(apk, rel)
        else Log.i(TAG, "Versione ${rel.versionName} pronta: si installa quando l'app va in background")
    }

    private fun download(base: String, token: String, rel: Release): File {
        val f = File(dir, "alfred-${rel.versionCode}.apk")
        if (f.exists() && f.length() == rel.size && sha256(f) == rel.sha256.lowercase()) return f
        dir.listFiles()?.forEach { it.delete() }                 // versioni vecchie o a metà
        val tmp = File(dir, f.name + ".part")
        http.newCall(Request.Builder().url("$base/app/android/alfred.apk")
            .header("Authorization", "Bearer $token").build()).execute().use { r ->
            if (!r.isSuccessful) error("download: HTTP ${r.code}")
            val body = r.body ?: error("download vuoto")
            body.byteStream().use { input ->
                tmp.outputStream().use { out ->
                    val buf = ByteArray(64 * 1024)
                    var done = 0L
                    var last = -1
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        out.write(buf, 0, n)
                        done += n
                        val pct = if (rel.size > 0) (done * 100 / rel.size).toInt() else 0
                        if (pct != last) { last = pct; _state.value = State.Downloading(rel, pct) }
                    }
                }
            }
        }
        if (tmp.length() != rel.size || sha256(tmp) != rel.sha256.lowercase()) {
            tmp.delete()
            error("l'APK scaricato non corrisponde (impronta o dimensione diversa)")
        }
        tmp.renameTo(f)
        return f
    }

    /** Quando l'app va in background: se un aggiornamento è pronto, si installa adesso. */
    fun onBackground() {
        val st = _state.value
        if (st is State.Ready) scope.launch(Dispatchers.IO) {
            val f = File(dir, "alfred-${st.rel.versionCode}.apk")
            if (f.exists() && settings.settings.first().autoUpdate) runCatching { install(f, st.rel) }
                .onFailure { _state.value = State.Failed(it.message ?: "installazione non riuscita") }
        }
    }

    /** Dal pulsante "Installa ora" (anche se l'app è aperta: si chiuderà e riaprirà aggiornata). */
    fun installNow() {
        val st = _state.value
        val rel = when (st) {
            is State.Ready -> st.rel
            is State.NeedsPermission -> st.rel
            is State.Available -> st.rel
            is State.WaitingWifi -> { check(manual = true); return }
            else -> return
        }
        val f = File(dir, "alfred-${rel.versionCode}.apk")
        if (!f.exists()) { check(manual = true); return }
        scope.launch(Dispatchers.IO) {
            runCatching { install(f, rel) }.onFailure { _state.value = State.Failed(it.message ?: "errore") }
        }
    }

    private suspend fun install(apk: File, rel: Release) = withContext(Dispatchers.IO) {
        val pm = context.packageManager
        if (!pm.canRequestPackageInstalls()) {
            _state.value = State.NeedsPermission(rel)
            Notifications.pushIntent(context, "Aggiornamento di Alfred pronto",
                "Per installarlo consenti ad Alfred di installare app (tocca qui), poi torna nell'app.",
                permissionIntent(context))
            return@withContext
        }
        _state.value = State.Installing(rel)
        val installer = pm.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
            setAppPackageName(context.packageName)
            setSize(apk.length())
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S)
                setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        }
        val id = installer.createSession(params)
        installer.openSession(id).use { session ->
            apk.inputStream().use { input ->
                session.openWrite("alfred.apk", 0, apk.length()).use { out ->
                    input.copyTo(out)
                    session.fsync(out)
                }
            }
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                (if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0)
            val pi = PendingIntent.getBroadcast(context, id,
                Intent(context, UpdateReceiver::class.java).setPackage(context.packageName), flags)
            Log.i(TAG, "Installo la versione ${rel.versionName} (${rel.versionCode})")
            session.commit(pi.intentSender)
        }
    }

    internal fun onInstallFailed(message: String) {
        _state.value = State.Failed(message)
    }

    private fun metered(): Boolean {
        val cm = context.getSystemService(android.net.ConnectivityManager::class.java) ?: return true
        return cm.isActiveNetworkMetered
    }

    private var wifiWatch: android.net.ConnectivityManager.NetworkCallback? = null

    /** Appena arriva una rete non a consumo (Wi-Fi), si riprova a scaricare. */
    private fun watchWifi() {
        if (wifiWatch != null) return
        val cm = context.getSystemService(android.net.ConnectivityManager::class.java) ?: return
        val cb = object : android.net.ConnectivityManager.NetworkCallback() {
            override fun onCapabilitiesChanged(network: android.net.Network, caps: android.net.NetworkCapabilities) {
                if (caps.hasCapability(android.net.NetworkCapabilities.NET_CAPABILITY_NOT_METERED) &&
                    _state.value is State.WaitingWifi) {
                    runCatching { cm.unregisterNetworkCallback(this) }
                    wifiWatch = null
                    onAnnounced()
                }
            }
        }
        runCatching { cm.registerDefaultNetworkCallback(cb); wifiWatch = cb }
    }

    private fun inForeground() =
        ProcessLifecycleOwner.get().lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)

    private fun sha256(f: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        f.inputStream().use { input ->
            val buf = ByteArray(64 * 1024)
            while (true) {
                val n = input.read(buf)
                if (n < 0) break
                md.update(buf, 0, n)
            }
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }

    companion object {
        const val TAG = "AlfredUpdate"

        fun permissionIntent(context: Context): Intent =
            Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${context.packageName}"))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }
}

/** Esito dell'installazione: se Android vuole una conferma la chiede (subito se l'app è aperta, se no notifica). */
class UpdateReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        val msg = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE).orEmpty()
        val updater = (context.applicationContext as? AlfredApp)?.container?.updater
        when (status) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val confirm = (if (Build.VERSION.SDK_INT >= 33)
                    intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                else intent.getParcelableExtra(Intent.EXTRA_INTENT)) ?: return
                confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                val foreground = ProcessLifecycleOwner.get().lifecycle.currentState
                    .isAtLeast(Lifecycle.State.STARTED)
                if (foreground) context.startActivity(confirm)
                else Notifications.pushIntent(context, "Aggiornamento di Alfred pronto",
                    "Tocca per installare la versione nuova.", confirm)
            }
            PackageInstaller.STATUS_SUCCESS -> Log.i(AppUpdater.TAG, "Aggiornamento installato")
            else -> {
                Log.w(AppUpdater.TAG, "Installazione non riuscita ($status): $msg")
                updater?.onInstallFailed(if (status == PackageInstaller.STATUS_FAILURE_CONFLICT ||
                    status == PackageInstaller.STATUS_FAILURE_INCOMPATIBLE)
                    "La versione installata è firmata con un'altra chiave: disinstalla Alfred una volta e " +
                        "installa l'APK firmato (docs/AGGIORNAMENTI.md)"
                else "Installazione non riuscita: $msg")
            }
        }
    }
}

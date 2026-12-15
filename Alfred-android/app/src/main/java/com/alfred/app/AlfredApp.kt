package com.alfred.app

import android.app.Application
import android.content.Context
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.ProcessLifecycleOwner
import com.alfred.app.data.AlfredRepository
import com.alfred.app.data.PlanStore
import com.alfred.app.data.ProgressRepository
import com.alfred.app.data.SettingsRepository
import com.alfred.app.net.AlfredSocket
import com.alfred.app.push.PushManager
import com.alfred.app.reminders.ReminderScheduler
import com.alfred.app.voice.Notifications
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class AlfredApp : Application() {
    lateinit var container: AppContainer
        private set

    override fun onCreate() {
        super.onCreate()
        Notifications.createChannels(this)
        container = AppContainer(this)
        // blocco dell'app: si riblocca quando resta in background oltre il tempo scelto
        ProcessLifecycleOwner.get().lifecycle.addObserver(object : androidx.lifecycle.DefaultLifecycleObserver {
            override fun onStart(owner: androidx.lifecycle.LifecycleOwner) {
                container.appLock.onAppForeground()
                container.repository.onAppForeground()
                container.updater.check()          // versione nuova? (al massimo ogni 30 minuti)
            }
            override fun onStop(owner: androidx.lifecycle.LifecycleOwner) {
                container.appLock.onAppBackground()
                container.updater.onBackground()   // aggiornamento pronto: si installa ora che l'app non è in uso
            }
        })
        container.updater.onStartup()
        PushManager.fetchToken(this) { container.repository.registerPushToken(it) }
    }
}

/** Dependency container minimale (niente Hilt per tenere il progetto leggero). */
class AppContainer(context: Context) {
    private val appContext = context.applicationContext
    val context: Context get() = appContext
    val appScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    val settings = SettingsRepository(appContext)
    val socket = AlfredSocket()
    val reminders = ReminderScheduler(appContext)
    val appLock = com.alfred.app.security.AppLockManager(appContext)
    val repository = AlfredRepository(appContext, socket, appScope, PlanStore(appContext), reminders, settings)
    val updater = com.alfred.app.data.AppUpdater(appContext, settings, appScope).also { u ->
        repository.onAppUpdate = { u.onAnnounced() }     // il server annuncia una versione nuova
    }
    val progress = ProgressRepository(
        appContext, socket, appScope, repository.plans,
        needKcal = repository.body.map { it?.need?.targetKcal }
            .stateIn(appScope, kotlinx.coroutines.flow.SharingStarted.Eagerly, null),
        kcalAlertsOn = settings.settings.map { it.kcalAlert }
            .stateIn(appScope, kotlinx.coroutines.flow.SharingStarted.Eagerly, true),
    )

    init {
        // (Ri)connette ogni volta che URL o token cambiano nelle impostazioni.
        appScope.launch {
            settings.settings
                .map { it.serverUrl to it.authToken }
                .distinctUntilChanged()
                .collect { (url, token) -> socket.connect(url, token) }
        }
        // Nuovo programma: se l'app è in primo piano lo gestisce il dialog, altrimenti notifica.
        appScope.launch {
            repository.newProposals.collect { ev ->
                val foreground = withContext(Dispatchers.Main) {
                    ProcessLifecycleOwner.get().lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)
                }
                if (!foreground) Notifications.planProposal(appContext, ev.plan.domain, ev.plan.title)
            }
        }
    }
}

val Context.container: AppContainer
    get() = (applicationContext as AlfredApp).container

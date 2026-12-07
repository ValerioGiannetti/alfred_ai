package com.alfred.app

import android.content.Intent
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import com.alfred.app.ui.AlfredRoot
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.security.LockScreen
import com.alfred.app.ui.theme.AlfredTheme
import com.alfred.app.voice.Notifications
import kotlinx.coroutines.flow.MutableStateFlow

/** FragmentActivity (sottoclasse di ComponentActivity) perché il BiometricPrompt lo richiede. */
class MainActivity : FragmentActivity() {

    /** Schermata da aprire quando si tocca una notifica (promemoria, nuovo programma, push). */
    private val deepLink = MutableStateFlow<String?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Status bar arancione con icone chiare (come la top bar), nav bar chiara
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.light(
                android.graphics.Color.WHITE, android.graphics.Color.WHITE,
            ),
        )
        deepLink.value = intent?.getStringExtra(Notifications.EXTRA_DEST)
        val lock = application.container.appLock
        val factory = viewModelFactory { initializer { MainViewModel(application.container) } }
        setContent {
            AlfredTheme {
                val config by lock.config.collectAsStateWithLifecycle()
                val locked by lock.locked.collectAsStateWithLifecycle()
                // contenuto nascosto nelle app recenti e niente screenshot quando il blocco è attivo
                LaunchedEffect(config.enabled, config.hideInRecents) {
                    if (config.enabled && config.hideInRecents) window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
                    else window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
                }
                if (config.enabled && locked) {
                    LockScreen(lock)
                } else {
                    val vm: MainViewModel = viewModel(factory = factory)
                    val link by deepLink.collectAsState()
                    AlfredRoot(vm, deepLink = link, onDeepLinkHandled = { deepLink.value = null })
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        intent.getStringExtra(Notifications.EXTRA_DEST)?.let { deepLink.value = it }
    }
}

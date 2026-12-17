package com.alfred.app.notify

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log
import com.alfred.app.device.DeviceCommands
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * Legge le notifiche SOLO delle app scelte in Impostazioni › Notifiche delle app (permesso «Accesso alle
 * notifiche» dato dall'utente nelle impostazioni di Android). Riconosce pacchi, spese e messaggi con un impegno
 * sul telefono e manda al server solo il risultato (POST /device/event, tipo app.notification).
 */
class AppNotificationListener : NotificationListenerService() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val recent = ArrayDeque<String>()     // doppioni: Android ripubblica spesso la stessa notifica

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        val pkg = sbn.packageName ?: return
        if (pkg == packageName) return
        AppNotifyPrefs.markSeen(this, pkg)        // anche le app con sole notifiche permanenti finiscono nell'elenco
        if (sbn.isOngoing) return                 // …ma quelle notifiche non si leggono
        val n = sbn.notification ?: return
        if (n.flags and Notification.FLAG_GROUP_SUMMARY != 0) return
        val cat = AppNotifyPrefs.category(this, pkg)
        if (cat == NotificationRules.IGNORE) return
        val ex = n.extras ?: return
        val title = ex.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
        val text = (ex.getCharSequence(Notification.EXTRA_BIG_TEXT) ?: ex.getCharSequence(Notification.EXTRA_TEXT))
            ?.toString().orEmpty()
        if (title.isBlank() && text.isBlank()) return
        if (NotificationRules.isOtp("$title $text")) return          // i codici di verifica non escono mai
        val sig = "$pkg|$title|$text".hashCode().toString()
        synchronized(recent) {
            if (sig in recent) return
            recent.addLast(sig)
            if (recent.size > 50) recent.removeFirst()
        }
        val app = AppNotifyPrefs.appLabel(this, pkg)
        val payload = when (cat) {
            NotificationRules.PACKAGE -> NotificationRules.parsePackage(title, text)?.let { p ->
                buildJsonObject {
                    put("kind", "package"); put("app", app); put("status", p.status); put("title", p.title)
                    p.tracking?.let { put("tracking", it) }
                }
            }
            NotificationRules.EXPENSE -> NotificationRules.parseExpense(title, text)?.let { e ->
                buildJsonObject {
                    put("kind", "expense"); put("app", app); put("amount", e.amount); put("currency", e.currency)
                    e.merchant?.let { put("merchant", it) }
                }
            }
            NotificationRules.MESSAGE -> if (NotificationRules.isCommitment(text)) buildJsonObject {
                put("kind", "message"); put("app", app); put("sender", title.take(60)); put("text", text.take(400))
            } else null
            else -> null
        } ?: return
        scope.launch {
            runCatching { DeviceCommands.postEvent(applicationContext, "app.notification", payload) }
                .onFailure { Log.w("AppNotifications", "Non inviata: ${it.message}") }
        }
    }

    /** Appena collegato: segna come viste le app con notifiche già nella tendina (solo i nomi, non le legge). */
    override fun onListenerConnected() {
        super.onListenerConnected()
        scope.launch {
            runCatching { activeNotifications }.getOrNull()?.forEach { sbn ->
                sbn.packageName?.takeIf { it != packageName }?.let { AppNotifyPrefs.markSeen(applicationContext, it) }
            }
        }
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }
}

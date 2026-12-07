package com.alfred.app.reminders

import android.app.NotificationManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.alfred.app.container
import com.alfred.app.net.AlfredJson
import com.alfred.app.net.ReminderSpec
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import java.time.LocalDate

/** Pulsante "✓ Fatto" sulla notifica del promemoria: spunta la voce di oggi senza aprire l'app. */
class ReminderActionReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACTION_DONE && intent.action != ACTION_SKIP) return
        val spec = intent.getStringExtra(ReminderReceiver.EXTRA_SPEC)
            ?.let { runCatching { AlfredJson.decodeFromString(ReminderSpec.serializer(), it) }.getOrNull() }
            ?: return
        context.getSystemService(NotificationManager::class.java).cancel(spec.key.hashCode())
        if (intent.action == ACTION_SKIP) return   // "Salta": niente da segnare
        if (spec.itemIndex < 0) return

        val pending = goAsync()
        CoroutineScope(Dispatchers.Default).launch {
            try {
                val c = context.container
                // il piano deve essere ancora quello attivo
                if (c.repository.activePlan(spec.domain) != null) {
                    c.progress.markDone(spec.domain, LocalDate.now(), spec.itemIndex)
                }
            } finally {
                pending.finish()
            }
        }
    }

    companion object {
        const val ACTION_DONE = "com.alfred.app.action.REMINDER_DONE"
        const val ACTION_SKIP = "com.alfred.app.action.REMINDER_SKIP"
    }
}

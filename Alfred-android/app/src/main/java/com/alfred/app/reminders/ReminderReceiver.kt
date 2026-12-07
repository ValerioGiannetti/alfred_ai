package com.alfred.app.reminders

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.alfred.app.net.AlfredJson
import com.alfred.app.net.ReminderSpec
import com.alfred.app.container
import com.alfred.app.voice.Notifications
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import java.time.LocalDate

/** Scatta all'orario del promemoria: mostra la notifica e riprogramma la settimana successiva. */
class ReminderReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACTION_REMINDER) return
        val spec = intent.getStringExtra(EXTRA_SPEC)
            ?.let { runCatching { AlfredJson.decodeFromString(ReminderSpec.serializer(), it) }.getOrNull() }
            ?: return

        val scheduler = ReminderScheduler(context)
        // Il piano potrebbe essere stato sostituito nel frattempo
        if (!scheduler.isStillActive(spec.key)) return

        val lead = scheduler.leadMinutes()
        scheduler.schedule(spec, lead) // stessa ora, settimana prossima
        if (!spec.check) {
            Notifications.reminder(context, spec, lead)
            return
        }
        // "Hai mangiato?": solo se il pasto non è già segnato e non c'è una foto del cibo nelle ultime 2 ore
        val pending = goAsync()
        CoroutineScope(Dispatchers.Default).launch {
            try {
                val c = context.container
                val today = LocalDate.now()
                val started = spec.startDate?.let { runCatching { LocalDate.parse(it) }.getOrNull() }
                if (c.repository.activePlan(spec.domain) == null || (started != null && today.isBefore(started))) return@launch
                val data = c.progress.snapshot()
                val done = data.day(spec.domain, today)?.done.orEmpty().contains(spec.itemIndex)
                val recentMeal = data.meals.any { it.ts > System.currentTimeMillis() - 2 * 3_600_000L }
                if (!done && !recentMeal) Notifications.mealCheck(context, spec)
            } finally {
                pending.finish()
            }
        }
    }

    companion object {
        const val ACTION_REMINDER = "com.alfred.app.action.REMINDER"
        const val EXTRA_SPEC = "spec"
    }
}

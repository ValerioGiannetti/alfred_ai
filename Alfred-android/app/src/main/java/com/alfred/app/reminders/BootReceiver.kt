package com.alfred.app.reminders

import android.app.AlarmManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * Gli allarmi di AlarmManager si perdono al riavvio e vanno ricalcolati se cambia ora/fuso.
 * (Qui si riprogrammano solo i promemoria: il servizio microfono NON può partire dal boot su Android 15.)
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            Intent.ACTION_BOOT_COMPLETED,
            Intent.ACTION_MY_PACKAGE_REPLACED,
            Intent.ACTION_TIME_CHANGED,
            Intent.ACTION_TIMEZONE_CHANGED,
            AlarmManager.ACTION_SCHEDULE_EXACT_ALARM_PERMISSION_STATE_CHANGED,
            -> {
                ReminderScheduler(context).restoreStored()
                com.alfred.app.device.AlfredAlarms.restore(context)     // sveglie e timer di Alfred
                com.alfred.app.device.DndControl.restore(context)       // silenzioso negli impegni
                com.alfred.app.places.PlaceFences.restore(context)      // luoghi da seguire
            }
        }
        // dopo un aggiornamento Android chiude l'app e, da Android 14, non lascia ripartire il microfono da solo:
        // una notifica che al tocco apre Alfred, e l'ascolto riparte (AlfredRoot avvia il servizio all'apertura)
        if (intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            com.alfred.app.voice.Notifications.push(
                context, "Alfred aggiornato alla ${com.alfred.app.BuildConfig.VERSION_NAME}",
                "Tocca per riaprirlo e riattivare l'ascolto di «Alfred».", "chat",
            )
        }
    }
}

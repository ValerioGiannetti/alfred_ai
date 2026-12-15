package com.alfred.app.device

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** Allarmi di AlarmManager per sveglie, timer e «Non disturbare», e i pulsanti della notifica della sveglia. */
class DeviceReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getStringExtra("id")
        when (intent.action) {
            FIRE -> id?.let { AlfredAlarms.fire(context, it) }
            DISMISS -> id?.let { AlfredAlarms.dismiss(context, it) }
            SNOOZE -> id?.let { AlfredAlarms.snooze(context, it, intent.getStringExtra("label") ?: "") }
            DND_ON -> DndControl.autoOn(context)
            DND_OFF -> DndControl.autoOff(context)
        }
    }

    companion object {
        const val FIRE = "com.alfred.app.ALARM_FIRE"
        const val DISMISS = "com.alfred.app.ALARM_DISMISS"
        const val SNOOZE = "com.alfred.app.ALARM_SNOOZE"
        const val DND_ON = "com.alfred.app.DND_ON"
        const val DND_OFF = "com.alfred.app.DND_OFF"
    }
}

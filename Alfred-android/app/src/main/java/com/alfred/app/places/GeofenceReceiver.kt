package com.alfred.app.places

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import com.alfred.app.device.DeviceCommands
import com.google.android.gms.location.Geofence
import com.google.android.gms.location.GeofencingEvent
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** Arrivo (dopo 2 minuti) o uscita da un luogo: lo dice al server con POST /device/event (place.event). */
class GeofenceReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val ev = GeofencingEvent.fromIntent(intent) ?: return
        if (ev.hasError()) {
            Log.w("GeofenceReceiver", "Errore del geofencing: ${ev.errorCode}")
            return
        }
        val transition = when (ev.geofenceTransition) {
            Geofence.GEOFENCE_TRANSITION_DWELL, Geofence.GEOFENCE_TRANSITION_ENTER -> "enter"
            Geofence.GEOFENCE_TRANSITION_EXIT -> "exit"
            else -> return
        }
        val ids = ev.triggeringGeofences?.map { it.requestId } ?: return
        val done = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                withTimeoutOrNull(20_000) {
                    ids.forEach { id ->
                        DeviceCommands.postEvent(context, "place.event", buildJsonObject {
                            put("placeId", id)
                            put("transition", transition)
                            put("ts", System.currentTimeMillis())
                        })
                    }
                }
            } finally {
                done.finish()
            }
        }
    }
}

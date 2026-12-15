package com.alfred.app.places

import android.Manifest
import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationManager
import android.os.Build
import android.util.Log
import androidx.core.content.ContextCompat
import com.alfred.app.net.AlfredJson
import com.google.android.gms.location.Geofence
import com.google.android.gms.location.GeofencingRequest
import com.google.android.gms.location.LocationServices
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * Luoghi da seguire (backend places.py → comando `places.set`).
 *
 * Il telefono tiene l'elenco in SharedPreferences e lo registra nel geofencing di Google Play: arrivo dopo 2 minuti
 * di permanenza (DWELL, niente falsi allarmi passando davanti) e uscita. Quando succede, GeofenceReceiver avvisa il
 * server. Le geofence spariscono al riavvio o all'aggiornamento dell'app: BootReceiver le registra di nuovo.
 *
 * Servono la posizione PRECISA e, da Android 10, «Consenti sempre» (posizione in background).
 */
@Serializable
data class PlaceFence(val id: String, val name: String, val lat: Double, val lng: Double, val radius: Int)

object PlaceFences {
    private const val TAG = "PlaceFences"
    private const val PREFS = "alfred_places"
    private const val KEY = "fences"
    private const val DWELL_MS = 120_000
    private val ser = ListSerializer(PlaceFence.serializer())

    fun all(ctx: Context): List<PlaceFence> = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        .getString(KEY, null)?.let { runCatching { AlfredJson.decodeFromString(ser, it) }.getOrNull() } ?: emptyList()

    fun fine(ctx: Context) = ContextCompat.checkSelfPermission(ctx, Manifest.permission.ACCESS_FINE_LOCATION) ==
        PackageManager.PERMISSION_GRANTED

    fun background(ctx: Context) = Build.VERSION.SDK_INT < 29 || ContextCompat.checkSelfPermission(
        ctx, Manifest.permission.ACCESS_BACKGROUND_LOCATION) == PackageManager.PERMISSION_GRANTED

    private fun pending(ctx: Context): PendingIntent = PendingIntent.getBroadcast(
        ctx, 4711, Intent(ctx, GeofenceReceiver::class.java),
        // il geofencing aggiunge i suoi dati all'intent: deve essere MUTABLE
        PendingIntent.FLAG_UPDATE_CURRENT or (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0),
    )

    /** Nuovo elenco dal server: salvato e registrato. (ok, messaggio) */
    fun set(ctx: Context, fences: List<PlaceFence>): Pair<Boolean, String> {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString(KEY, AlfredJson.encodeToString(ser, fences.take(100))).apply()
        return register(ctx)
    }

    @SuppressLint("MissingPermission")
    fun register(ctx: Context): Pair<Boolean, String> {
        val client = LocationServices.getGeofencingClient(ctx)
        client.removeGeofences(pending(ctx))
        val fences = all(ctx)
        if (fences.isEmpty()) return true to "nessun luogo da seguire"
        if (!fine(ctx) || !background(ctx)) {
            return false to "manca il permesso della posizione precisa con «Consenti sempre»: nell'app di Alfred " +
                "vai in Impostazioni → Luoghi"
        }
        val req = GeofencingRequest.Builder()
            .setInitialTrigger(0)                // all'avvio non segnala «sei già qui»
            .addGeofences(fences.map { f ->
                Geofence.Builder()
                    .setRequestId(f.id)
                    .setCircularRegion(f.lat, f.lng, f.radius.toFloat().coerceAtLeast(80f))
                    .setExpirationDuration(Geofence.NEVER_EXPIRE)
                    .setTransitionTypes(Geofence.GEOFENCE_TRANSITION_DWELL or Geofence.GEOFENCE_TRANSITION_EXIT)
                    .setLoiteringDelay(DWELL_MS)
                    .build()
            })
            .build()
        return try {
            client.addGeofences(req, pending(ctx))
                .addOnFailureListener { Log.w(TAG, "Luoghi non registrati: ${it.message}") }
            true to "${fences.size} luoghi seguiti"
        } catch (e: SecurityException) {
            false to "permesso della posizione negato"
        }
    }

    fun restore(ctx: Context) {
        if (all(ctx).isNotEmpty()) register(ctx)
    }

    /** Posizione attuale precisa per «questa è casa mia» (al massimo 12 secondi). */
    @SuppressLint("MissingPermission")
    fun currentLocation(ctx: Context): Location? {
        if (!fine(ctx)) return null
        val lm = ctx.getSystemService(LocationManager::class.java) ?: return null
        val provider = when {
            lm.isProviderEnabled(LocationManager.GPS_PROVIDER) -> LocationManager.GPS_PROVIDER
            lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER) -> LocationManager.NETWORK_PROVIDER
            else -> return null
        }
        if (Build.VERSION.SDK_INT >= 30) {
            var result: Location? = null
            val latch = CountDownLatch(1)
            lm.getCurrentLocation(provider, null, ctx.mainExecutor) { loc -> result = loc; latch.countDown() }
            latch.await(12, TimeUnit.SECONDS)
            result?.let { return it }
        }
        // ripiego: l'ultima posizione nota, se recente (5 minuti)
        return listOf(LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER)
            .mapNotNull { runCatching { lm.getLastKnownLocation(it) }.getOrNull() }
            .filter { System.currentTimeMillis() - it.time < 5 * 60_000 }
            .minByOrNull { it.accuracy }
    }
}

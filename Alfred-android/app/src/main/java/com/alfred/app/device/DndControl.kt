package com.alfred.app.device

import android.app.AlarmManager
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.util.Log
import com.alfred.app.net.AlfredJson
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer

/**
 * «Non disturbare» (backend device_control.py → dnd.set e dnd.plan).
 *
 * Serve il permesso «Accesso Non disturbare», dato una volta da Impostazioni di Android.
 * - `set(on, minutes)`: su richiesta dell'utente; con i minuti si spegne da solo alla fine.
 * - `applyPlan(windows)`: «silenzioso durante gli impegni». Il telefono programma accensione e spegnimento per
 *   ogni impegno di oggi e domani: funziona anche senza rete.
 * Regola: le accensioni AUTOMATICHE non toccano un «Non disturbare» già acceso da te, e gli spegnimenti automatici
 * tolgono solo quello acceso da Alfred.
 */
@Serializable
data class DndWindow(val start: Long, val end: Long, val title: String = "")

object DndControl {
    private const val TAG = "AlfredDnd"
    private const val PREFS = "alfred_dnd"
    private const val OURS = "ours"
    private const val PLAN = "plan"
    private const val PLANNED = "planned"
    private val ser = ListSerializer(DndWindow.serializer())

    private fun nm(ctx: Context) = ctx.getSystemService(NotificationManager::class.java)
    private fun prefs(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun granted(ctx: Context) = nm(ctx).isNotificationPolicyAccessGranted

    private fun isOn(ctx: Context) = nm(ctx).currentInterruptionFilter != NotificationManager.INTERRUPTION_FILTER_ALL

    /** Richiesta dell'utente. (ok, messaggio) */
    fun set(ctx: Context, on: Boolean, minutes: Int?): Pair<Boolean, String> {
        if (!granted(ctx)) return false to "manca il permesso «Accesso Non disturbare»: nell'app di Alfred vai in " +
            "Impostazioni → Sveglie e silenzioso e concedilo"
        return if (on) {
            if (!isOn(ctx)) {
                nm(ctx).setInterruptionFilter(NotificationManager.INTERRUPTION_FILTER_PRIORITY)
                prefs(ctx).edit().putBoolean(OURS, true).apply()
            }
            if (minutes != null) at(ctx, System.currentTimeMillis() + minutes * 60_000L, DeviceReceiver.DND_OFF, 9000)
            true to (if (minutes != null) "Non disturbare per $minutes minuti" else "Non disturbare acceso")
        } else {
            // chiesto dall'utente: si spegne anche se l'aveva acceso lui
            nm(ctx).setInterruptionFilter(NotificationManager.INTERRUPTION_FILTER_ALL)
            prefs(ctx).edit().putBoolean(OURS, false).apply()
            true to "Non disturbare spento"
        }
    }

    /** Accensione automatica (inizio di un impegno): solo se non è già acceso. */
    fun autoOn(ctx: Context) {
        if (!granted(ctx) || isOn(ctx)) return
        nm(ctx).setInterruptionFilter(NotificationManager.INTERRUPTION_FILTER_PRIORITY)
        prefs(ctx).edit().putBoolean(OURS, true).apply()
        Log.i(TAG, "Silenzioso acceso per un impegno")
    }

    /** Spegnimento automatico: solo se l'ha acceso Alfred e nessun altro impegno è in corso. */
    fun autoOff(ctx: Context) {
        if (!granted(ctx) || !prefs(ctx).getBoolean(OURS, false)) return
        val now = System.currentTimeMillis()
        if (plan(ctx).any { now >= it.start && now < it.end - 30_000 }) return
        nm(ctx).setInterruptionFilter(NotificationManager.INTERRUPTION_FILTER_ALL)
        prefs(ctx).edit().putBoolean(OURS, false).apply()
        Log.i(TAG, "Silenzioso spento")
    }

    fun plan(ctx: Context): List<DndWindow> = prefs(ctx).getString(PLAN, null)
        ?.let { runCatching { AlfredJson.decodeFromString(ser, it) }.getOrNull() } ?: emptyList()

    /** Nuovo piano degli impegni: sostituisce le accensioni/spegnimenti programmati. */
    fun applyPlan(ctx: Context, windows: List<DndWindow>): Pair<Boolean, String> {
        val old = prefs(ctx).getInt(PLANNED, 0)
        for (i in 0 until old) {
            cancel(ctx, DeviceReceiver.DND_ON, 1000 + i)
            cancel(ctx, DeviceReceiver.DND_OFF, 5000 + i)
        }
        val now = System.currentTimeMillis()
        val ws = windows.filter { it.end > now }.sortedBy { it.start }.take(40)
        prefs(ctx).edit().putString(PLAN, AlfredJson.encodeToString(ser, ws)).putInt(PLANNED, ws.size).apply()
        ws.forEachIndexed { i, w ->
            if (w.start > now) at(ctx, w.start, DeviceReceiver.DND_ON, 1000 + i)
            at(ctx, w.end, DeviceReceiver.DND_OFF, 5000 + i)
        }
        if (ws.any { now >= it.start && now < it.end }) autoOn(ctx) else autoOff(ctx)
        if (ws.isEmpty()) autoOff(ctx)
        val ok = ws.isEmpty() || granted(ctx)
        return ok to if (ok) "${ws.size} impegni programmati" else "manca il permesso «Accesso Non disturbare»"
    }

    /** Dopo un riavvio. */
    fun restore(ctx: Context) {
        applyPlan(ctx, plan(ctx))
    }

    private fun intent(ctx: Context, action: String, code: Int, flags: Int) = PendingIntent.getBroadcast(
        ctx, code, Intent(ctx, DeviceReceiver::class.java).setAction(action), PendingIntent.FLAG_IMMUTABLE or flags)

    private fun at(ctx: Context, whenMs: Long, action: String, code: Int) {
        val am = ctx.getSystemService(AlarmManager::class.java)
        val pi = intent(ctx, action, code, PendingIntent.FLAG_UPDATE_CURRENT) ?: return
        try {
            am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, whenMs, pi)
        } catch (e: SecurityException) {
            am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, whenMs, pi)
        }
    }

    private fun cancel(ctx: Context, action: String, code: Int) {
        intent(ctx, action, code, PendingIntent.FLAG_NO_CREATE)?.let {
            ctx.getSystemService(AlarmManager::class.java).cancel(it)
        }
    }
}

package com.alfred.app.device

import android.Manifest
import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.os.Build
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.alfred.app.MainActivity
import com.alfred.app.net.AlfredJson
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime

/**
 * Sveglie e timer di Alfred (backend device_control.py → comandi alarm.set / timer.set / alarm.cancel).
 *
 * Li fa suonare l'app stessa: da background Android non lascia aprire l'app Orologio. Ogni sveglia è un
 * `AlarmManager.setAlarmClock` (orario esatto, icona della sveglia nella barra) salvato in SharedPreferences, così
 * BootReceiver la riprogramma dopo un riavvio. Quando scatta: notifica sul canale «Sveglie e timer» con il suono
 * della sveglia che si ripete finché non tocchi Spegni o Ancora 5 minuti (FLAG_INSISTENT), a schermo intero se
 * Android lo permette.
 */
@Serializable
data class AlarmSpec(
    val id: String,
    /** "alarm" o "timer" */
    val kind: String,
    val time: String? = null,
    val date: String? = null,
    /** giorni della settimana 1 = lunedì … 7 = domenica; vuoto = una volta sola */
    val days: List<Int> = emptyList(),
    val label: String = "",
    /** prossimo squillo, epoch ms */
    val at: Long = 0,
)

object AlfredAlarms {
    private const val TAG = "AlfredAlarms"
    const val CHANNEL = "alfred_alarm"
    private const val PREFS = "alfred_alarms"
    private const val KEY = "specs"
    private val ser = ListSerializer(AlarmSpec.serializer())
    private val DAY_IT = listOf("lun", "mar", "mer", "gio", "ven", "sab", "dom")

    fun all(ctx: Context): List<AlarmSpec> = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        .getString(KEY, null)?.let { runCatching { AlfredJson.decodeFromString(ser, it) }.getOrNull() } ?: emptyList()

    private fun save(ctx: Context, list: List<AlarmSpec>) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        .edit().putString(KEY, AlfredJson.encodeToString(ser, list)).apply()

    /** Prossimo squillo dopo `now`, oppure null (sveglia singola già passata). */
    fun next(spec: AlarmSpec, now: ZonedDateTime = ZonedDateTime.now()): Long? {
        if (spec.kind == "timer") return spec.at.takeIf { it > now.toInstant().toEpochMilli() }
        val t = runCatching { LocalTime.parse(spec.time) }.getOrNull() ?: return null
        if (spec.date != null && spec.days.isEmpty()) {
            val at = runCatching { LocalDate.parse(spec.date) }.getOrNull()?.atTime(t)?.atZone(now.zone) ?: return null
            return at.toInstant().toEpochMilli().takeIf { at.isAfter(now) }
        }
        for (i in 0..7) {
            val d = now.toLocalDate().plusDays(i.toLong())
            if (spec.days.isNotEmpty() && d.dayOfWeek.value !in spec.days) continue
            val at = d.atTime(t).atZone(now.zone)
            if (at.isAfter(now)) return at.toInstant().toEpochMilli()
        }
        return null
    }

    fun describe(s: AlarmSpec): String {
        val label = if (s.label.isNotBlank()) " «${s.label}»" else ""
        if (s.kind == "timer") {
            val left = ((s.at - System.currentTimeMillis()) / 60_000).coerceAtLeast(0)
            val end = Instant.ofEpochMilli(s.at).atZone(ZoneId.systemDefault()).toLocalTime().withNano(0)
            return "timer$label: suona alle $end (tra $left min)"
        }
        val days = when {
            s.days == listOf(1, 2, 3, 4, 5) -> "dal lunedì al venerdì"
            s.days.size == 7 -> "tutti i giorni"
            s.days.isNotEmpty() -> s.days.joinToString(", ") { DAY_IT[it - 1] }
            s.date != null -> "il ${s.date}"
            else -> "una volta"
        }
        return "sveglia ${s.time} $days$label"
    }

    /** Nuova sveglia o timer: salvata e programmata. Ritorna la descrizione, o null se l'orario è già passato. */
    fun add(ctx: Context, spec: AlarmSpec): String? {
        val at = next(spec) ?: return null
        val s = spec.copy(at = at)
        save(ctx, all(ctx).filter { it.id != s.id } + s)
        schedule(ctx, s)
        return describe(s)
    }

    /** Toglie per id, «tutte», «timer», etichetta o ora. Ritorna quelle tolte. */
    fun cancel(ctx: Context, match: String): List<AlarmSpec> {
        val m = match.trim().lowercase()
        val list = all(ctx)
        val gone = list.filter { s ->
            m == "tutte" || m == "tutti" || s.id == m || (m == "timer" && s.kind == "timer") ||
                (m.isNotEmpty() && s.label.lowercase().contains(m)) || s.time == m.replace('.', ':').padStart(5, '0')
        }
        gone.forEach { unschedule(ctx, it.id) }
        save(ctx, list - gone.toSet())
        return gone
    }

    private fun pending(ctx: Context, id: String, create: Boolean): PendingIntent? = PendingIntent.getBroadcast(
        ctx, ("alarm-$id").hashCode(),
        Intent(ctx, DeviceReceiver::class.java).setAction(DeviceReceiver.FIRE).putExtra("id", id),
        PendingIntent.FLAG_IMMUTABLE or (if (create) PendingIntent.FLAG_UPDATE_CURRENT else PendingIntent.FLAG_NO_CREATE),
    )

    private fun schedule(ctx: Context, s: AlarmSpec) {
        val am = ctx.getSystemService(AlarmManager::class.java)
        val pi = pending(ctx, s.id, true) ?: return
        val show = PendingIntent.getActivity(ctx, 0, Intent(ctx, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        try {
            am.setAlarmClock(AlarmManager.AlarmClockInfo(s.at, show), pi)
        } catch (e: SecurityException) {   // senza il permesso delle sveglie esatte: qualche minuto di ritardo possibile
            Log.w(TAG, "Sveglia esatta non permessa, uso quella normale")
            am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, s.at, pi)
        }
    }

    private fun unschedule(ctx: Context, id: String) {
        pending(ctx, id, false)?.let { ctx.getSystemService(AlarmManager::class.java).cancel(it) }
        ctx.getSystemService(NotificationManager::class.java).cancel(id.hashCode())
    }

    /** Dopo un riavvio o un cambio di ora: riprogramma, e toglie le singole già passate. */
    fun restore(ctx: Context) {
        val keep = all(ctx).mapNotNull { s -> next(s)?.let { s.copy(at = it) } }
        save(ctx, keep)
        keep.forEach { schedule(ctx, it) }
    }

    /** È ora: suona; le sveglie che si ripetono si riprogrammano, le altre si tolgono. */
    fun fire(ctx: Context, id: String) {
        val s = all(ctx).firstOrNull { it.id == id } ?: return
        ring(ctx, s)
        val nextAt = if (s.days.isNotEmpty()) next(s, ZonedDateTime.now().plusMinutes(1)) else null
        save(ctx, all(ctx).filter { it.id != id } + listOfNotNull(nextAt?.let { s.copy(at = it) }))
        if (nextAt != null) schedule(ctx, s.copy(at = nextAt))
    }

    fun snooze(ctx: Context, id: String, label: String) {
        ctx.getSystemService(NotificationManager::class.java).cancel(id.hashCode())
        add(ctx, AlarmSpec(id = "$id-s", kind = "timer", label = label,
            at = System.currentTimeMillis() + 5 * 60_000))
    }

    fun createChannel(ctx: Context) {
        val ch = NotificationChannel(CHANNEL, "Sveglie e timer", NotificationManager.IMPORTANCE_HIGH).apply {
            description = "Sveglie e timer impostati con Alfred"
            setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM),
                AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
            enableVibration(true)
        }
        ctx.getSystemService(NotificationManager::class.java).createNotificationChannel(ch)
    }

    private fun ring(ctx: Context, s: AlarmSpec) {
        if (Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS)
            != PackageManager.PERMISSION_GRANTED) {
            Log.w(TAG, "Sveglia ${s.id}: notifiche non permesse, non posso suonare")
            return
        }
        createChannel(ctx)
        fun action(a: String, code: Int) = PendingIntent.getBroadcast(
            ctx, ("$a-${s.id}").hashCode() + code,
            Intent(ctx, DeviceReceiver::class.java).setAction(a).putExtra("id", s.id).putExtra("label", s.label),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val open = PendingIntent.getActivity(ctx, s.id.hashCode(), Intent(ctx, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE)
        val title = if (s.kind == "timer") "Timer finito" else "Sveglia ${s.time ?: ""}".trim()
        val n = NotificationCompat.Builder(ctx, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
            .setContentTitle(title)
            .setContentText(s.label.ifBlank { "Alfred" })
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setOngoing(true)
            .setAutoCancel(false)
            .setTimeoutAfter(10 * 60_000L)
            .setFullScreenIntent(open, true)
            .setContentIntent(open)
            .addAction(0, "Spegni", action(DeviceReceiver.DISMISS, 1))
            .addAction(0, "Ancora 5 minuti", action(DeviceReceiver.SNOOZE, 2))
            .build()
        n.flags = n.flags or Notification.FLAG_INSISTENT     // il suono si ripete finché non si tocca
        ctx.getSystemService(NotificationManager::class.java).notify(s.id.hashCode(), n)
    }

    fun dismiss(ctx: Context, id: String) = ctx.getSystemService(NotificationManager::class.java).cancel(id.hashCode())

    /** Android 14+: le notifiche a schermo intero vanno permesse dall'utente (Impostazioni → app). */
    fun canFullScreen(ctx: Context) = Build.VERSION.SDK_INT < 34 ||
        ctx.getSystemService(NotificationManager::class.java).canUseFullScreenIntent()
}

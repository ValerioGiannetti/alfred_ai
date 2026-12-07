package com.alfred.app.reminders

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.util.Log
import com.alfred.app.net.AlfredJson
import com.alfred.app.net.ReminderSpec
import com.alfred.app.net.WeekPlan
import com.alfred.app.ui.screens.dayIndex
import kotlinx.serialization.builtins.ListSerializer
import java.time.DayOfWeek
import java.time.ZonedDateTime
import java.time.temporal.TemporalAdjusters

/**
 * Promemoria locali dei piani confermati.
 * - Ogni voce con orario "HH:mm" → un allarme settimanale (giorno + ora - anticipo).
 * - Quando scatta, ReminderReceiver mostra la notifica e riprogramma la settimana dopo.
 * - Le specifiche sono salvate in SharedPreferences: BootReceiver le riprogramma dopo un riavvio.
 * - Funziona offline: non dipende dal server né da Firebase.
 */
class ReminderScheduler(context: Context) {

    private val ctx = context.applicationContext
    private val alarm = ctx.getSystemService(AlarmManager::class.java)
    private val prefs = ctx.getSharedPreferences("alfred_reminders", Context.MODE_PRIVATE)
    private val listSer = ListSerializer(ReminderSpec.serializer())

    /** Crea i promemoria a partire da un piano. */
    fun buildSpecs(plan: WeekPlan, mealCheck: Boolean = false): List<ReminderSpec> = plan.days.flatMap { day ->
        val idx = dayIndex(day.day) ?: return@flatMap emptyList()
        day.items.flatMapIndexed { i, item ->
            val time = item.time?.trim()?.takeIf { TIME.matches(it) && item.notify } ?: return@flatMapIndexed emptyList()
            val spec = ReminderSpec(
                key = "${plan.domain}-${idx + 1}-$i-$time",
                domain = plan.domain,
                itemIndex = i,
                weekday = idx + 1,
                time = time,
                title = item.title,
                body = listOfNotNull(item.detail, item.tag).joinToString(" · ").ifBlank { null },
                startDate = plan.startDate,
            )
            // "Hai mangiato?" un'ora dopo i pasti (non oltre mezzanotte)
            val check = if (mealCheck && plan.domain == com.alfred.app.net.Domain.NUTRITION) {
                val (h, m) = TIME.matchEntire(time)!!.destructured
                val minutes = h.toInt() * 60 + m.toInt() + CHECK_AFTER_MIN
                if (minutes < 24 * 60) spec.copy(key = "check-${spec.key}", time = "%02d:%02d".format(minutes / 60, minutes % 60),
                    check = true) else null
            } else null
            listOfNotNull(spec, check)
        }
    }

    /** Sostituisce TUTTI i promemoria con quelli dei piani attivi. */
    fun reschedule(
        activePlans: Collection<WeekPlan>, leadMinutes: Int, enabled: Boolean, mealCheck: Boolean = true,
    ): List<ReminderSpec> {
        cancelAll()
        val specs = if (enabled) activePlans.flatMap { buildSpecs(it, mealCheck) } else emptyList()
        prefs.edit()
            .putString(KEY_SPECS, AlfredJson.encodeToString(listSer, specs))
            .putInt(KEY_LEAD, leadMinutes)
            .apply()
        specs.forEach { schedule(it, leadMinutes) }
        Log.i(TAG, "Programmati ${specs.size} promemoria (anticipo $leadMinutes min)")
        return specs
    }

    /** Dopo riavvio / cambio fuso orario: riprogramma quanto salvato. */
    fun restoreStored() {
        val lead = prefs.getInt(KEY_LEAD, 0)
        stored().forEach { schedule(it, lead) }
    }

    fun stored(): List<ReminderSpec> = prefs.getString(KEY_SPECS, null)
        ?.let { runCatching { AlfredJson.decodeFromString(listSer, it) }.getOrNull() }
        .orEmpty()

    fun isStillActive(key: String) = stored().any { it.key == key }

    fun leadMinutes() = prefs.getInt(KEY_LEAD, 0)

    fun canScheduleExact(): Boolean =
        Build.VERSION.SDK_INT < Build.VERSION_CODES.S || alarm.canScheduleExactAlarms()

    fun schedule(spec: ReminderSpec, leadMinutes: Int) {
        val notBefore = spec.startDate?.let { runCatching { java.time.LocalDate.parse(it) }.getOrNull() }
        val lead = if (spec.check) 0 else leadMinutes   // il controllo scatta all'ora esatta
        val at = nextTrigger(spec.weekday, spec.time, lead, notBefore = notBefore)?.toInstant()?.toEpochMilli() ?: return
        val pi = pendingIntent(spec, create = true) ?: return
        try {
            if (canScheduleExact()) {
                alarm.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)
            } else {
                // Senza permesso "sveglie esatte" il sistema può ritardare di qualche minuto
                alarm.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)
            }
        } catch (e: SecurityException) {
            alarm.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)
        }
    }

    private fun cancelAll() {
        stored().forEach { spec ->
            pendingIntent(spec, create = false)?.let { alarm.cancel(it); it.cancel() }
        }
    }

    private fun pendingIntent(spec: ReminderSpec, create: Boolean): PendingIntent? {
        val intent = Intent(ctx, ReminderReceiver::class.java)
            .setAction(ReminderReceiver.ACTION_REMINDER)
            // l'URI rende unico il PendingIntent per ogni promemoria
            .setData(Uri.parse("alfred://reminder/${Uri.encode(spec.key)}"))
            .putExtra(ReminderReceiver.EXTRA_SPEC, AlfredJson.encodeToString(ReminderSpec.serializer(), spec))
        val flags = PendingIntent.FLAG_IMMUTABLE or
            if (create) PendingIntent.FLAG_UPDATE_CURRENT else PendingIntent.FLAG_NO_CREATE
        return PendingIntent.getBroadcast(ctx, 0, intent, flags)
    }

    companion object {
        private const val TAG = "Reminders"
        private const val KEY_SPECS = "specs"
        private const val KEY_LEAD = "lead_minutes"
        const val CHECK_AFTER_MIN = 60
        private val TIME = Regex("""^([01]?\d|2[0-3])[:.]([0-5]\d)$""")

        /**
         * Prossima occorrenza di (giorno 1..7, "HH:mm") meno l'anticipo, sempre nel futuro e mai prima
         * del primo giorno del programma ([notBefore]).
         */
        fun nextTrigger(
            weekday: Int, time: String, leadMinutes: Int,
            now: ZonedDateTime = ZonedDateTime.now(), notBefore: java.time.LocalDate? = null,
        ): ZonedDateTime? {
            val m = TIME.matchEntire(time.trim()) ?: return null
            val (h, min) = m.destructured
            val from = if (notBefore != null && notBefore.isAfter(now.toLocalDate()))
                now.with(notBefore).withHour(0).withMinute(0) else now
            var t = from.with(TemporalAdjusters.nextOrSame(DayOfWeek.of(weekday.coerceIn(1, 7))))
                .withHour(h.toInt()).withMinute(min.toInt()).withSecond(0).withNano(0)
                .minusMinutes(leadMinutes.toLong())
            while (!t.isAfter(now)) t = t.plusWeeks(1)
            return t
        }
    }
}

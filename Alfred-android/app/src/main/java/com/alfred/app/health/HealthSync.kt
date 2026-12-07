package com.alfred.app.health

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.aggregate.AggregateMetric
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.ActiveCaloriesBurnedRecord
import androidx.health.connect.client.records.HeartRateRecord
import androidx.health.connect.client.records.RestingHeartRateRecord
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.request.AggregateRequest
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import com.alfred.app.net.HealthDay
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/**
 * Lettura da Health Connect: passi, calorie attive, battito, battito a riposo e sonno, riassunti per giorno.
 * Qualsiasi app o dispositivo che scrive su Health Connect (smartwatch, Google Fit, il bracciale fatto in casa)
 * arriva ad Alfred da qui. Solo lettura, solo con i permessi dell'utente, solo mentre l'app è aperta.
 */
object HealthSync {
    const val PROVIDER = "com.google.android.apps.healthdata"

    val PERMISSIONS = setOf(
        HealthPermission.getReadPermission(StepsRecord::class),
        HealthPermission.getReadPermission(ActiveCaloriesBurnedRecord::class),
        HealthPermission.getReadPermission(HeartRateRecord::class),
        HealthPermission.getReadPermission(RestingHeartRateRecord::class),
        HealthPermission.getReadPermission(SleepSessionRecord::class),
    )

    enum class Availability { AVAILABLE, NEEDS_UPDATE, UNAVAILABLE }

    fun availability(context: Context): Availability =
        when (HealthConnectClient.getSdkStatus(context, PROVIDER)) {
            HealthConnectClient.SDK_AVAILABLE -> Availability.AVAILABLE
            HealthConnectClient.SDK_UNAVAILABLE_PROVIDER_UPDATE_REQUIRED -> Availability.NEEDS_UPDATE
            else -> Availability.UNAVAILABLE
        }

    /** Play Store per installare o aggiornare Health Connect (Android 13 e precedenti). */
    fun installIntent(): Intent = Intent(Intent.ACTION_VIEW).apply {
        data = Uri.parse("market://details?id=$PROVIDER&url=healthconnect%3A%2F%2Fonboarding")
        setPackage("com.android.vending")
        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }

    suspend fun granted(context: Context): Set<String> {
        if (availability(context) != Availability.AVAILABLE) return emptySet()
        return runCatching {
            HealthConnectClient.getOrCreate(context).permissionController.getGrantedPermissions()
        }.getOrDefault(emptySet())
    }

    /** Ultimi [days] giorni (oggi compreso). Ogni metrica senza permesso o senza dati resta null. */
    suspend fun readDays(context: Context, days: Int = 7): List<HealthDay> {
        val ok = granted(context)
        if (ok.isEmpty()) return emptyList()
        val client = HealthConnectClient.getOrCreate(context)
        val zone = ZoneId.systemDefault()
        val today = LocalDate.now(zone)
        val hhmm = DateTimeFormatter.ofPattern("HH:mm")
        val canSteps = HealthPermission.getReadPermission(StepsRecord::class) in ok
        val canKcal = HealthPermission.getReadPermission(ActiveCaloriesBurnedRecord::class) in ok
        val canHr = HealthPermission.getReadPermission(HeartRateRecord::class) in ok
        val canRest = HealthPermission.getReadPermission(RestingHeartRateRecord::class) in ok
        val canSleep = HealthPermission.getReadPermission(SleepSessionRecord::class) in ok

        return (days - 1 downTo 0).mapNotNull { back ->
            val day = today.minusDays(back.toLong())
            val start = day.atStartOfDay(zone).toInstant()
            val end = day.plusDays(1).atStartOfDay(zone).toInstant()
            runCatching {
                val metrics = buildSet<AggregateMetric<*>> {
                    if (canSteps) add(StepsRecord.COUNT_TOTAL)
                    if (canKcal) add(ActiveCaloriesBurnedRecord.ACTIVE_CALORIES_TOTAL)
                    if (canHr) { add(HeartRateRecord.BPM_AVG); add(HeartRateRecord.BPM_MIN); add(HeartRateRecord.BPM_MAX) }
                    if (canRest) add(RestingHeartRateRecord.BPM_AVG)
                }
                val agg = if (metrics.isEmpty()) null else
                    client.aggregate(AggregateRequest(metrics, TimeRangeFilter.between(start, end)))
                // sonno: la notte che finisce in questo giorno (dalle 18 del giorno prima alle 15)
                var sleepMin: Int? = null
                var sleepStart: String? = null
                var sleepEnd: String? = null
                if (canSleep) {
                    val from = day.minusDays(1).atTime(18, 0).atZone(zone).toInstant()
                    val to = day.atTime(15, 0).atZone(zone).toInstant()
                    val sessions = client.readRecords(
                        ReadRecordsRequest(SleepSessionRecord::class, TimeRangeFilter.between(from, to))
                    ).records.filter { it.endTime.isAfter(from) && !it.endTime.isAfter(to) }
                    if (sessions.isNotEmpty()) {
                        sleepMin = sessions.sumOf { java.time.Duration.between(it.startTime, it.endTime).toMinutes() }.toInt()
                        sleepStart = sessions.minOf { it.startTime }.atZone(zone).format(hhmm)
                        sleepEnd = sessions.maxOf { it.endTime }.atZone(zone).format(hhmm)
                    }
                }
                val sources = buildSet<String> {
                    agg?.dataOrigins?.forEach { add(it.packageName) }
                }.take(5)
                HealthDay(
                    date = day.toString(),
                    steps = agg?.get(StepsRecord.COUNT_TOTAL),
                    activeKcal = agg?.get(ActiveCaloriesBurnedRecord.ACTIVE_CALORIES_TOTAL)?.inKilocalories?.toLong(),
                    avgHr = agg?.get(HeartRateRecord.BPM_AVG),
                    minHr = agg?.get(HeartRateRecord.BPM_MIN),
                    maxHr = agg?.get(HeartRateRecord.BPM_MAX),
                    restingHr = agg?.get(RestingHeartRateRecord.BPM_AVG),
                    sleepMin = sleepMin, sleepStart = sleepStart, sleepEnd = sleepEnd,
                    sources = sources,
                ).takeIf { it.hasData() }
            }.getOrNull()
        }
    }
}

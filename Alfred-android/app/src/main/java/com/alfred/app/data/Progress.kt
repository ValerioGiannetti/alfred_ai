package com.alfred.app.data

import com.alfred.app.net.FoodItem
import kotlinx.serialization.Serializable
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.temporal.TemporalAdjusters

/**
 * Registro di un giorno per un dominio. Fotografa il piano di QUEL giorno (titoli/kcal),
 * così lo storico resta corretto anche quando il programma cambia.
 */
@Serializable
data class DayRecord(
    val domain: String,
    /** "yyyy-MM-dd" */
    val date: String,
    val planId: String,
    val titles: List<String> = emptyList(),
    /** kcal per voce (0 = sconosciuto). */
    val kcal: List<Int> = emptyList(),
    /** Indici delle voci completate. */
    val done: List<Int> = emptyList(),
) {
    val total: Int get() = titles.size
    /** null nei giorni di riposo (nessuna voce). */
    val adherence: Float? get() = if (total == 0) null else done.distinct().size.toFloat() / total
}

/** Pasto registrato: da foto (con analisi dell'agent) o manuale. */
@Serializable
data class MealLog(
    val id: String,
    val date: String,
    val ts: Long,
    val title: String,
    val kcal: Int,
    val protein: Float? = null,
    val carbs: Float? = null,
    val fat: Float? = null,
    val items: List<FoodItem> = emptyList(),
    /** Pasto del piano a cui corrisponde (null = extra fuori piano). */
    val plannedItemIndex: Int? = null,
    /** Miniatura salvata in filesDir/meals/. */
    val photoPath: String? = null,
)

/** Sessione di un esercizio fatta con il coach a fotocamera. */
@Serializable
data class WorkoutLog(
    val id: String,
    val date: String,
    val ts: Long,
    val title: String,
    val exercise: String,
    val itemIndex: Int? = null,
    val sets: List<com.alfred.app.net.WorkoutSetPayload> = emptyList(),
    val durationSec: Int = 0,
    /** Calcolate dal server (null finché non arriva workout.result). */
    val kcal: Int? = null,
    val feedback: String? = null,
) {
    val totalReps: Int get() = sets.sumOf { it.reps }
}

@Serializable
data class ProgressData(
    /** chiave "domain|yyyy-MM-dd" */
    val days: Map<String, DayRecord> = emptyMap(),
    val meals: List<MealLog> = emptyList(),
    val workouts: List<WorkoutLog> = emptyList(),
    /** planId → data (yyyy-MM-dd) di attivazione: da lì in poi si contano i giorni. */
    val planStarts: Map<String, String> = emptyMap(),
) {
    fun day(domain: String, date: LocalDate): DayRecord? = days[key(domain, date)]

    companion object {
        fun key(domain: String, date: LocalDate) = "$domain|$date"
    }
}

/** Statistiche per i grafici: funzioni pure, facili da testare. */
object ProgressStats {

    fun monday(of: LocalDate = LocalDate.now()): LocalDate =
        of.with(TemporalAdjusters.previousOrSame(DayOfWeek.MONDAY))

    fun weekDates(of: LocalDate = LocalDate.now()): List<LocalDate> =
        monday(of).let { m -> List(7) { m.plusDays(it.toLong()) } }

    /** Aderenza % per ciascuna delle ultime [weeks] settimane (null = nessun dato). */
    fun weeklyAdherence(data: ProgressData, domain: String, weeks: Int = 8, today: LocalDate = LocalDate.now()): List<Pair<LocalDate, Float?>> {
        val thisMonday = monday(today)
        return (weeks - 1 downTo 0).map { w ->
            val start = thisMonday.minusWeeks(w.toLong())
            var done = 0
            var total = 0
            for (d in 0..6) {
                val date = start.plusDays(d.toLong())
                if (date.isAfter(today)) break
                data.day(domain, date)?.let { done += it.done.distinct().size; total += it.total }
            }
            start to (if (total == 0) null else done.toFloat() / total)
        }
    }

    /** Aderenza dell'intera settimana corrente fino a oggi. */
    fun currentWeek(data: ProgressData, domain: String, today: LocalDate = LocalDate.now()): Float? =
        weeklyAdherence(data, domain, 1, today).firstOrNull()?.second

    /**
     * Giorni consecutivi "riusciti" (≥ 80% delle voci), contando all'indietro.
     * Oggi conta solo se già riuscito; i giorni di riposo non interrompono la serie.
     */
    fun streak(data: ProgressData, domain: String, today: LocalDate = LocalDate.now()): Int {
        var count = 0
        var date = today
        val todayRec = data.day(domain, today)
        if (todayRec == null || (todayRec.adherence ?: 1f) < GOOD) date = today.minusDays(1)
        repeat(365) {
            val rec = data.day(domain, date) ?: return count
            val a = rec.adherence
            if (a != null) {
                if (a < GOOD) return count
                count++
            }
            date = date.minusDays(1)
        }
        return count
    }

    data class KcalDay(val date: LocalDate, val consumed: Int, val target: Int)

    /**
     * Calorie del giorno: pasti fotografati/registrati + pasti del piano spuntati senza foto
     * (si assume siano stati mangiati come previsto). Obiettivo = somma kcal del piano.
     */
    fun kcalFor(data: ProgressData, date: LocalDate, fallbackTarget: Int = 0): KcalDay {
        val iso = date.toString()
        val meals = data.meals.filter { it.date == iso }
        val rec = data.day(com.alfred.app.net.Domain.NUTRITION, date)
        val linked = meals.mapNotNull { it.plannedItemIndex }.toSet()
        val fromPlan = if (rec == null) 0
            else rec.done.distinct().filter { it !in linked }.sumOf { rec.kcal.getOrElse(it) { 0 } }
        // obiettivo: kcal del programma per quel giorno; senza programma (o non ancora iniziato) il fabbisogno
        val planTarget = rec?.kcal?.sum() ?: 0
        return KcalDay(date, meals.sumOf { it.kcal } + fromPlan, if (planTarget > 0) planTarget else fallbackTarget)
    }

    fun kcalWeek(data: ProgressData, today: LocalDate = LocalDate.now(), fallbackTarget: Int = 0) =
        weekDates(today).map { kcalFor(data, it, fallbackTarget) }

    /** Voci completate per giorno della settimana corrente. */
    fun doneWeek(data: ProgressData, domain: String, today: LocalDate = LocalDate.now()): List<Pair<Int, Int>> =
        weekDates(today).map { d -> data.day(domain, d).let { (it?.done?.distinct()?.size ?: 0) to (it?.total ?: 0) } }

    /** kcal bruciate per giorno della settimana corrente (sessioni con il coach). */
    fun burnedWeek(data: ProgressData, today: LocalDate = LocalDate.now()): List<Int> =
        weekDates(today).map { d -> data.workouts.filter { it.date == d.toString() }.sumOf { it.kcal ?: 0 } }

    private const val GOOD = 0.8f
}

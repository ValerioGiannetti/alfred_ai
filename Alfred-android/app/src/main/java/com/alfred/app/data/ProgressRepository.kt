package com.alfred.app.data

import android.content.Context
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import com.alfred.app.net.AlfredJson
import com.alfred.app.net.AlfredSocket
import com.alfred.app.net.Envelope
import com.alfred.app.net.FoodItem
import com.alfred.app.net.MealLogPayload
import com.alfred.app.net.MsgType
import com.alfred.app.net.PlanProgress
import com.alfred.app.net.WeekPlan
import com.alfred.app.net.WorkoutResult
import com.alfred.app.net.WorkoutSession
import com.alfred.app.net.WorkoutSetPayload
import com.alfred.app.net.decodePayload
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import com.alfred.app.ui.screens.dayIndex
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File
import java.time.LocalDate
import java.util.UUID

private val Context.progressStore by preferencesDataStore(name = "alfred_progress")

/**
 * Check di pasti/esercizi, pasti fotografati e storico per i grafici.
 * Tutto salvato sul telefono; ogni modifica viene anche inviata al server
 * (plan.progress / meal.log) così gli agent possono adattare i programmi.
 */
class ProgressRepository(
    context: Context,
    private val socket: AlfredSocket,
    private val scope: CoroutineScope,
    private val activePlans: StateFlow<Map<String, WeekPlan>>,
    /** Fabbisogno giornaliero dal profilo (null = sconosciuto): obiettivo quando non c'è un programma. */
    private val needKcal: StateFlow<Int?> = MutableStateFlow(null),
    /** Interruttore "Avvisami se supero il fabbisogno". */
    private val kcalAlertsOn: StateFlow<Boolean> = MutableStateFlow(true),
) {
    /** "Con questo pasto superi il fabbisogno": al massimo un avviso per giorno. */
    private val _kcalAlerts = kotlinx.coroutines.flow.MutableSharedFlow<String>(extraBufferCapacity = 4)
    val kcalAlerts: kotlinx.coroutines.flow.SharedFlow<String> = _kcalAlerts
    private val alertedDays = mutableSetOf<String>()
    private val ctx = context.applicationContext
    private val key = stringPreferencesKey("progress_json")
    private val mutex = Mutex()
    private val ready = CompletableDeferred<Unit>()

    private val _data = MutableStateFlow(ProgressData())
    val data: StateFlow<ProgressData> = _data.asStateFlow()

    /** Risposte del server alle sessioni appena salvate (per mostrare kcal e commento). */
    private val _workoutResults = MutableSharedFlow<WorkoutResult>(extraBufferCapacity = 4)
    val workoutResults: SharedFlow<WorkoutResult> = _workoutResults.asSharedFlow()

    init {
        scope.launch {
            socket.incoming.collect { env ->
                if (env.type == MsgType.WORKOUT_RESULT) env.decodePayload<WorkoutResult>()?.let { onWorkoutResult(it) }
                if (env.type == MsgType.MEAL_ADD) env.decodePayload<com.alfred.app.net.MealAdd>()?.let { onMealFromChat(it) }
            }
        }
        scope.launch {
            _data.value = ctx.progressStore.data.first()[key]
                ?.let { runCatching { AlfredJson.decodeFromString(ProgressData.serializer(), it) }.getOrNull() }
                ?: ProgressData()
            ready.complete(Unit)
            // ogni volta che cambiano i piani attivi: registra l'inizio e crea i giorni mancanti
            activePlans.collect { plans ->
                mutex.withLock {
                    var d = _data.value
                    plans.values.forEach { d = ensureDays(d, it) }
                    if (d != _data.value) persist(d)
                }
            }
        }
    }

    // ---------------- Check ----------------

    /** Spunta/de-spunta una voce. Solo oggi e giorni passati. */
    fun toggle(domain: String, date: LocalDate, index: Int) = scope.launch {
        if (date.isAfter(LocalDate.now())) return@launch
        update(domain, date) { rec ->
            val done = if (index in rec.done) rec.done - index else (rec.done + index).distinct()
            rec.copy(done = done)
        }?.let { sendProgress(it, index, index in it.done) }
    }

    /** Dal pulsante "✓ Fatto" della notifica. */
    /** Dati aggiornati, aspettando il caricamento iniziale (serve ai receiver che partono ad app chiusa). */
    suspend fun snapshot(): ProgressData {
        ready.await()
        return _data.value
    }

    suspend fun markDone(domain: String, date: LocalDate, index: Int) {
        update(domain, date) { rec -> rec.copy(done = (rec.done + index).distinct()) }
            ?.let { sendProgress(it, index, true) }
    }

    private suspend fun update(domain: String, date: LocalDate, block: (DayRecord) -> DayRecord): DayRecord? {
        ready.await()
        return mutex.withLock {
            var d = _data.value
            val plan = activePlans.value[domain]
            val k = ProgressData.key(domain, date)
            val existing = d.days[k]
            val rec = existing ?: plan?.let { recordFor(it, date) } ?: return@withLock null
            val updated = block(rec)
            d = d.copy(days = d.days + (k to updated))
            persist(d)
            updated
        }
    }

    private fun sendProgress(rec: DayRecord, index: Int, done: Boolean) {
        socket.send(
            Envelope.of(
                MsgType.PLAN_PROGRESS,
                PlanProgress(
                    domain = rec.domain, planId = rec.planId, date = rec.date, itemIndex = index,
                    title = rec.titles.getOrElse(index) { "" }, done = done,
                    doneCount = rec.done.distinct().size, total = rec.total,
                ),
            )
        )
    }

    // ---------------- Pasti ----------------

    /**
     * Registra un pasto (da foto analizzata o manuale). Se collegato a un pasto del piano,
     * quel pasto viene anche spuntato.
     */
    fun logMeal(
        title: String,
        items: List<FoodItem>,
        kcal: Int,
        plannedIndex: Int?,
        photoJpeg: ByteArray?,
        date: LocalDate = LocalDate.now(),
    ) = scope.launch {
        ready.await()
        val id = UUID.randomUUID().toString()
        val path = photoJpeg?.let { savePhoto(id, it) }
        val meal = MealLog(
            id = id, date = date.toString(), ts = System.currentTimeMillis(), title = title, kcal = kcal,
            protein = items.mapNotNull { it.protein }.takeIf { it.isNotEmpty() }?.sum(),
            carbs = items.mapNotNull { it.carbs }.takeIf { it.isNotEmpty() }?.sum(),
            fat = items.mapNotNull { it.fat }.takeIf { it.isNotEmpty() }?.sum(),
            items = items, plannedItemIndex = plannedIndex, photoPath = path,
        )
        val target = needKcal.value ?: 0
        val before = ProgressStats.kcalFor(_data.value, date, target)
        mutex.withLock {
            val d = _data.value
            persist(d.copy(meals = (d.meals + meal).takeLast(MAX_MEALS)))
        }
        val after = ProgressStats.kcalFor(_data.value, date, target)
        if (kcalAlertsOn.value && after.target > 0 && before.consumed <= after.target && after.consumed > after.target &&
            alertedDays.add(date.toString())) {
            val fmt = java.text.NumberFormat.getIntegerInstance(java.util.Locale.ITALIAN)
            val source = if (before.target > 0 && (_data.value.day(com.alfred.app.net.Domain.NUTRITION, date)?.kcal?.sum() ?: 0) > 0)
                "del programma" else "del tuo fabbisogno"
            _kcalAlerts.tryEmit(
                "Con «$title» arrivi a ${fmt.format(after.consumed)} kcal" +
                    (if (date == LocalDate.now()) " oggi" else "") + ": ${fmt.format(after.consumed - after.target)} oltre " +
                    "l'obiettivo $source (${fmt.format(after.target)} kcal). Un giorno ogni tanto non cambia nulla; " +
                    "se capita spesso, il nutrizionista può aiutarti a ritarare il piano.",
            )
        }
        socket.send(
            Envelope.of(
                MsgType.MEAL_LOG,
                MealLogPayload(meal.id, meal.date, meal.title, meal.kcal, meal.protein, meal.carbs, meal.fat,
                    meal.items, meal.plannedItemIndex, meal.ts),
            )
        )
        if (plannedIndex != null) markDone(com.alfred.app.net.Domain.NUTRITION, date, plannedIndex)
    }

    /** Pasto detto in chat: lo salva come gli altri e, se corrisponde a un pasto del programma, lo spunta. */
    private fun onMealFromChat(m: com.alfred.app.net.MealAdd) {
        val date = runCatching { LocalDate.parse(m.date) }.getOrDefault(LocalDate.now())
        val plannedIndex = m.plannedTitle?.let { wanted ->
            val plan = activePlans.value[com.alfred.app.net.Domain.NUTRITION] ?: return@let null
            if (!plan.startedBy(date)) return@let null
            val titles = recordFor(plan, date).titles.map { it.lowercase().trim() }
            val w = wanted.lowercase().trim()
            titles.indexOfFirst { it == w }.takeIf { it >= 0 }
                ?: titles.indexOfFirst { it.startsWith(w) || w.startsWith(it) }.takeIf { it >= 0 }
        }
        logMeal(m.title.replaceFirstChar { it.titlecase() }, m.items, m.kcal, plannedIndex, null, date)
    }

    fun deleteMeal(id: String) = scope.launch {
        ready.await()
        mutex.withLock {
            val d = _data.value
            d.meals.firstOrNull { it.id == id }?.photoPath?.let { runCatching { File(it).delete() } }
            persist(d.copy(meals = d.meals.filterNot { it.id == id }))
        }
    }

    private suspend fun savePhoto(id: String, jpeg: ByteArray): String? = withContext(Dispatchers.IO) {
        runCatching {
            val dir = File(ctx.filesDir, "meals").apply { mkdirs() }
            File(dir, "$id.jpg").apply { writeBytes(jpeg) }.absolutePath
        }.getOrNull()
    }

    // ---------------- Allenamenti con il coach ----------------

    /**
     * Salva la sessione, spunta l'esercizio nel piano se completato e la invia al server,
     * che risponde con workout.result (kcal dal Compendium + commento del personal trainer).
     */
    fun logWorkout(
        title: String,
        detail: String?,
        exercise: String,
        itemIndex: Int?,
        planId: String?,
        sets: List<WorkoutSetPayload>,
        startedAt: Long,
        endedAt: Long,
        weightKg: Float?,
        completed: Boolean,
        date: LocalDate = LocalDate.now(),
    ) = scope.launch {
        ready.await()
        val log = WorkoutLog(
            id = UUID.randomUUID().toString(), date = date.toString(), ts = endedAt, title = title,
            exercise = exercise, itemIndex = itemIndex, sets = sets,
            durationSec = ((endedAt - startedAt) / 1000).toInt(),
        )
        mutex.withLock {
            val d = _data.value
            persist(d.copy(workouts = (d.workouts + log).takeLast(MAX_MEALS)))
        }
        socket.send(
            Envelope.of(
                MsgType.WORKOUT_SESSION,
                WorkoutSession(
                    sessionId = log.id, planId = planId, date = log.date, itemIndex = itemIndex,
                    title = title, detail = detail, exercise = exercise,
                    startedAt = startedAt, endedAt = endedAt, durationSec = log.durationSec,
                    weightKg = weightKg, sets = sets,
                ),
            )
        )
        if (completed && itemIndex != null) markDone(com.alfred.app.net.Domain.TRAINING, date, itemIndex)
    }

    private suspend fun onWorkoutResult(r: WorkoutResult) {
        ready.await()
        mutex.withLock {
            val d = _data.value
            if (d.workouts.none { it.id == r.sessionId }) return@withLock
            persist(d.copy(workouts = d.workouts.map {
                if (it.id == r.sessionId) it.copy(kcal = r.kcal, feedback = r.feedback) else it
            }))
        }
        _workoutResults.emit(r)
    }

    // ---------------- Interni ----------------

    /** Crea i DayRecord dal giorno di attivazione del piano (max 60 giorni indietro) fino a oggi. */
    private fun ensureDays(data: ProgressData, plan: WeekPlan): ProgressData {
        val planId = plan.id ?: return data
        val today = LocalDate.now()
        var d = data
        // il programma conta dal suo primo giorno (deciso dal server), non dal momento della conferma
        val startIso = plan.startDate ?: d.planStarts[planId] ?: today.toString()
        if (d.planStarts[planId] != startIso) d = d.copy(planStarts = d.planStarts + (planId to startIso))
        val start = LocalDate.parse(startIso)
        val earliest = today.minusDays(60)
        var date: LocalDate = if (start.isBefore(earliest)) earliest else start
        val newDays = d.days.toMutableMap()
        while (!date.isAfter(today)) {
            val k = ProgressData.key(plan.domain, date)
            val existing = newDays[k]
            // Se oggi il piano è cambiato, il registro di oggi segue il nuovo piano (si perdono i check di oggi)
            if (existing == null || (date == today && existing.planId != planId && existing.done.isEmpty())) {
                newDays[k] = recordFor(plan, date)
            }
            date = date.plusDays(1)
        }
        val cutoff = today.minusDays(KEEP_DAYS).toString()
        return d.copy(
            days = newDays.filterValues { it.date >= cutoff },
            meals = d.meals.filter { it.date >= cutoff },
            workouts = d.workouts.filter { it.date >= cutoff },
        )
    }

    private fun recordFor(plan: WeekPlan, date: LocalDate): DayRecord {
        val weekdayIdx = date.dayOfWeek.value - 1 // lunedì = 0
        val day = plan.days.firstOrNull { dayIndex(it.day) == weekdayIdx }
        val items = day?.items.orEmpty()
        return DayRecord(
            domain = plan.domain,
            date = date.toString(),
            planId = plan.id ?: "",
            titles = items.map { it.title },
            kcal = items.map { it.kcalOrParsed() ?: 0 },
        )
    }

    private suspend fun persist(d: ProgressData) {
        _data.value = d
        ctx.progressStore.edit { it[key] = AlfredJson.encodeToString(ProgressData.serializer(), d) }
    }

    companion object {
        private const val KEEP_DAYS = 180L
        private const val MAX_MEALS = 600
    }
}

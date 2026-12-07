package com.alfred.app.training

import kotlin.math.abs

/** Eventi prodotti dal contatore, da trasformare in voce/feedback in UI. */
sealed interface CoachEvent {
    data class Rep(val count: Int, val faults: Set<String>) : CoachEvent
    data class Partial(val cue: String) : CoachEvent
    data class Fault(val code: String, val cue: String) : CoachEvent
    data class HoldSecond(val seconds: Int) : CoachEvent
}

/** Stato istantaneo per l'interfaccia. */
data class CoachFrame(
    val visible: Boolean,
    val angle: Float?,
    /** 0 = posizione di riposo, 1 = picco raggiunto. */
    val progress: Float,
    val reps: Int,
    val partials: Int,
    val holdMs: Long,
    /** Errore attivo in questo momento (null = esecuzione ok). */
    val activeFault: String?,
)

data class SetSummary(
    val reps: Int,
    val partials: Int,
    val durationSec: Int,
    val avgRepSec: Float?,
    val avgPeakAngle: Float?,
    val faults: Map<String, Int>,
    val holdSec: Int?,
)

/**
 * Conta le ripetizioni di UNA serie a partire dagli angoli articolari.
 *
 * Per ogni ripetizione: RIPOSO → (esce dalla soglia di riposo) → MOVIMENTO → (supera la soglia di picco)
 * → PICCO → (rientra oltre la soglia di riposo) = 1 ripetizione. L'isteresi tra le due soglie evita
 * conteggi doppi per piccole oscillazioni; un movimento che si allontana dal riposo di almeno
 * `partialMargin` gradi ma non arriva al picco è una ripetizione PARZIALE (non contata, con suggerimento).
 * Gli errori di forma sono validi solo se persistono per qualche frame (filtro anti-rumore).
 */
class RepCounter(private val spec: ExerciseSpec) {

    private enum class Phase { REST, MOVING, PEAK }

    private var phase = Phase.REST
    private var smoothed: Float? = null
    private var reps = 0
    private var partials = 0
    private var startTs = -1L
    private var lastTs = -1L
    private var repStartTs = 0L
    private var bestProgress = 0f
    private var extreme = 0f
    private val repDurations = mutableListOf<Long>()
    private val peakAngles = mutableListOf<Float>()
    private val repFaults = mutableSetOf<String>()
    private val faultCounts = mutableMapOf<String, Int>()
    private val faultStreak = mutableMapOf<String, Int>()
    private var holdMs = 0L
    private var lastHoldSecond = 0
    private var activeFault: String? = null

    private val span = abs(spec.restThreshold - spec.peakThreshold).coerceAtLeast(1f)

    /** Gradi di allontanamento dalla posizione di riposo verso il picco (≤ 0 = in riposo). */
    private fun away(a: Float) = if (spec.peakIsLow) spec.restThreshold - a else a - spec.restThreshold

    fun feed(pose: PoseView?, tsMs: Long): Pair<CoachFrame, List<CoachEvent>> {
        val events = mutableListOf<CoachEvent>()
        if (startTs < 0) startTs = tsMs
        val dt = if (lastTs < 0) 0L else (tsMs - lastTs).coerceIn(0L, 500L)
        lastTs = tsMs

        val visible = pose != null && spec.keyPoints(pose.side).all { pose.vis(it) >= MIN_VISIBILITY }
        if (pose == null || !visible) {
            faultStreak.clear()
            activeFault = null
            return frame(false, 0f) to events
        }

        val raw = spec.mainAngle(pose)
        val a = smoothed?.let { it + ALPHA * (raw - it) } ?: raw
        smoothed = a

        // ---- errori di forma (persistenti per FAULT_FRAMES frame) ----
        activeFault = null
        val checkForm = spec.isHold || phase != Phase.REST
        for (rule in spec.rules) {
            val bad = checkForm && rule.violated(pose)
            val streak = if (bad) (faultStreak[rule.code] ?: 0) + 1 else 0
            faultStreak[rule.code] = streak
            if (streak >= FAULT_FRAMES) {
                activeFault = rule.cue
                if (streak == FAULT_FRAMES) {
                    if (spec.isHold) faultCounts.merge(rule.code, 1, Int::plus) else repFaults += rule.code
                    events += CoachEvent.Fault(rule.code, rule.cue)
                }
            }
        }

        if (spec.isHold) {
            if (activeFault == null) {
                holdMs += dt
                val sec = (holdMs / 1000).toInt()
                if (sec > lastHoldSecond) { lastHoldSecond = sec; events += CoachEvent.HoldSecond(sec) }
            }
            return frame(true, 1f, a) to events
        }

        // ---- macchina a stati delle ripetizioni ----
        val progress = (away(a) / span).coerceIn(0f, 1f)
        when (phase) {
            Phase.REST -> if (away(a) > 0f) {
                phase = Phase.MOVING
                repStartTs = tsMs
                bestProgress = progress
                extreme = a
                repFaults.clear()
            }
            Phase.MOVING -> {
                bestProgress = maxOf(bestProgress, progress)
                extreme = if (spec.peakIsLow) minOf(extreme, a) else maxOf(extreme, a)
                if (progress >= 1f) {
                    phase = Phase.PEAK
                } else if (away(a) <= 0f) {
                    if (bestProgress * span >= spec.partialMargin) {
                        partials++
                        events += CoachEvent.Partial(spec.partialCue)
                    }
                    phase = Phase.REST
                }
            }
            Phase.PEAK -> {
                extreme = if (spec.peakIsLow) minOf(extreme, a) else maxOf(extreme, a)
                if (away(a) <= 0f) {
                    val dur = tsMs - repStartTs
                    if (dur >= MIN_REP_MS) {
                        reps++
                        repDurations += dur
                        peakAngles += extreme
                        repFaults.forEach { faultCounts.merge(it, 1, Int::plus) }
                        events += CoachEvent.Rep(reps, repFaults.toSet())
                    }
                    phase = Phase.REST
                }
            }
        }
        return frame(true, progress, a) to events
    }

    private fun frame(visible: Boolean, progress: Float, angle: Float? = smoothed) =
        CoachFrame(visible, angle, progress, reps, partials, holdMs, activeFault)

    fun summary(): SetSummary = SetSummary(
        reps = reps,
        partials = partials,
        durationSec = if (startTs < 0 || lastTs < 0) 0 else ((lastTs - startTs) / 1000).toInt(),
        avgRepSec = repDurations.takeIf { it.isNotEmpty() }?.average()?.toFloat()?.div(1000f),
        avgPeakAngle = peakAngles.takeIf { it.isNotEmpty() }?.average()?.toFloat(),
        faults = faultCounts.toMap(),
        holdSec = if (spec.isHold) (holdMs / 1000).toInt() else null,
    )

    companion object {
        const val MIN_VISIBILITY = 0.5f
        /** Peso del nuovo valore nel filtro esponenziale dell'angolo (0..1). */
        private const val ALPHA = 0.45f
        private const val FAULT_FRAMES = 4
        /** Ripetizioni più veloci di così sono rumore. */
        private const val MIN_REP_MS = 400L
    }
}

/** Sceglie il lato più visibile alla fotocamera (o entrambi per gli esercizi frontali). */
fun choosePoseView(spec: ExerciseSpec, world: List<P3>, visibility: FloatArray): PoseView {
    if (spec.sideMode == Side.BOTH) return PoseView(world, visibility, Side.BOTH)
    fun score(s: Side) = spec.keyPoints(s).sumOf { visibility.getOrElse(it) { 0f }.toDouble() }
    return PoseView(world, visibility, if (score(Side.RIGHT) > score(Side.LEFT)) Side.RIGHT else Side.LEFT)
}

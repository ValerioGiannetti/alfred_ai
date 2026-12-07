package com.alfred.app.training

import com.alfred.app.net.PlanItem
import java.util.Locale
import kotlin.math.acos
import kotlin.math.sqrt

/** Punto 3D (coordinate "world" di MediaPipe, in metri, centrate sulle anche). */
data class P3(val x: Float, val y: Float, val z: Float)

/** Indici dei 33 punti di MediaPipe Pose usati qui. */
object Lm {
    const val L_SHOULDER = 11; const val R_SHOULDER = 12
    const val L_ELBOW = 13; const val R_ELBOW = 14
    const val L_WRIST = 15; const val R_WRIST = 16
    const val L_HIP = 23; const val R_HIP = 24
    const val L_KNEE = 25; const val R_KNEE = 26
    const val L_ANKLE = 27; const val R_ANKLE = 28

    /** Segmenti dello scheletro da disegnare. */
    val BONES = listOf(
        11 to 12, 11 to 13, 13 to 15, 12 to 14, 14 to 16, 11 to 23, 12 to 24, 23 to 24,
        23 to 25, 25 to 27, 24 to 26, 26 to 28, 27 to 31, 28 to 32, 27 to 29, 28 to 30,
    )
}

/** Angolo in gradi nel vertice b del triangolo a-b-c (0..180). */
fun angle(a: P3, b: P3, c: P3): Float {
    val v1x = a.x - b.x; val v1y = a.y - b.y; val v1z = a.z - b.z
    val v2x = c.x - b.x; val v2y = c.y - b.y; val v2z = c.z - b.z
    val dot = v1x * v2x + v1y * v2y + v1z * v2z
    val n = sqrt(v1x * v1x + v1y * v1y + v1z * v1z) * sqrt(v2x * v2x + v2y * v2y + v2z * v2z)
    if (n == 0f) return 0f
    return Math.toDegrees(acos((dot / n).coerceIn(-1f, 1f)).toDouble()).toFloat()
}

/** Angolo (gradi) tra il segmento a→b e la verticale (in MediaPipe world l'asse y punta in basso). */
fun angleFromVertical(a: P3, b: P3): Float = angle(P3(a.x, a.y + 1f, a.z), a, b).let { 180f - it }

enum class ExerciseKind { SQUAT, PUSH_UP, BICEP_CURL, LUNGE, SHOULDER_PRESS, LATERAL_RAISE, DEADLIFT, PLANK }

/** Lato del corpo usato per gli angoli. */
enum class Side { LEFT, RIGHT, BOTH }

/** Un errore di esecuzione controllato frame per frame. */
class FormRule(
    val code: String,
    val cue: String,
    /** true = errore presente in questo frame. */
    val violated: (pose: PoseView) -> Boolean,
)

/**
 * Definizione di un esercizio per il contatore.
 * La ripetizione parte dalla posizione di RIPOSO, raggiunge il PICCO e torna al riposo.
 * `peakIsLow`: true se al picco l'angolo è più piccolo (squat: ginocchio piegato).
 */
class ExerciseSpec(
    val kind: ExerciseKind,
    val label: String,
    val viewHint: String,
    /** Angolo principale (con lato già scelto). */
    val mainAngle: (PoseView) -> Float,
    val sideMode: Side = Side.LEFT,
    val peakIsLow: Boolean = true,
    val restThreshold: Float = 160f,
    val peakThreshold: Float = 90f,
    /** Margine oltre il quale un movimento non completato conta come ripetizione parziale. */
    val partialMargin: Float = 30f,
    val partialCue: String = "Completa il movimento",
    val isHold: Boolean = false,
    val rules: List<FormRule> = emptyList(),
    /** Punti che devono essere visibili. */
    val keyPoints: (Side) -> List<Int>,
)

/** Vista della posa con il lato scelto (il più visibile alla fotocamera). */
class PoseView(val world: List<P3>, val visibility: FloatArray, val side: Side) {
    private fun pick(l: Int, r: Int) = if (side == Side.RIGHT) r else l
    val shoulder get() = world[pick(Lm.L_SHOULDER, Lm.R_SHOULDER)]
    val elbow get() = world[pick(Lm.L_ELBOW, Lm.R_ELBOW)]
    val wrist get() = world[pick(Lm.L_WRIST, Lm.R_WRIST)]
    val hip get() = world[pick(Lm.L_HIP, Lm.R_HIP)]
    val knee get() = world[pick(Lm.L_KNEE, Lm.R_KNEE)]
    val ankle get() = world[pick(Lm.L_ANKLE, Lm.R_ANKLE)]

    fun avg(l: Int, r: Int) = world[l].let { a -> world[r].let { b -> P3((a.x + b.x) / 2, (a.y + b.y) / 2, (a.z + b.z) / 2) } }
    fun vis(i: Int) = visibility.getOrElse(i) { 0f }
}

private fun pts(l: List<Int>, r: List<Int>): (Side) -> List<Int> = { s ->
    when (s) { Side.LEFT -> l; Side.RIGHT -> r; Side.BOTH -> l + r }
}

private val LEG_L = listOf(Lm.L_SHOULDER, Lm.L_HIP, Lm.L_KNEE, Lm.L_ANKLE)
private val LEG_R = listOf(Lm.R_SHOULDER, Lm.R_HIP, Lm.R_KNEE, Lm.R_ANKLE)
private val ARM_L = listOf(Lm.L_SHOULDER, Lm.L_ELBOW, Lm.L_WRIST, Lm.L_HIP)
private val ARM_R = listOf(Lm.R_SHOULDER, Lm.R_ELBOW, Lm.R_WRIST, Lm.R_HIP)
private val BODY_L = listOf(Lm.L_SHOULDER, Lm.L_ELBOW, Lm.L_WRIST, Lm.L_HIP, Lm.L_ANKLE)
private val BODY_R = listOf(Lm.R_SHOULDER, Lm.R_ELBOW, Lm.R_WRIST, Lm.R_HIP, Lm.R_ANKLE)

/** Catalogo degli esercizi supportati. Soglie di partenza: tarale sui tuoi video se serve. */
object Exercises {

    val all: Map<ExerciseKind, ExerciseSpec> = listOf(
        ExerciseSpec(
            ExerciseKind.SQUAT, "Squat", "Mettiti di lato, corpo intero inquadrato",
            mainAngle = { angle(it.hip, it.knee, it.ankle) },
            restThreshold = 160f, peakThreshold = 100f, partialMargin = 30f,
            partialCue = "Scendi un po' di più",
            rules = listOf(
                FormRule("torso", "Tieni il petto alto") { angleFromVertical(it.hip, it.shoulder) > 55f },
            ),
            keyPoints = pts(LEG_L, LEG_R),
        ),
        ExerciseSpec(
            ExerciseKind.PUSH_UP, "Piegamenti", "Telefono a terra di lato, corpo intero inquadrato",
            mainAngle = { angle(it.shoulder, it.elbow, it.wrist) },
            restThreshold = 155f, peakThreshold = 95f, partialMargin = 25f,
            partialCue = "Scendi con il petto più vicino a terra",
            rules = listOf(
                FormRule("hips", "Tieni il bacino allineato") { angle(it.shoulder, it.hip, it.ankle) < 155f },
            ),
            keyPoints = pts(BODY_L, BODY_R),
        ),
        ExerciseSpec(
            ExerciseKind.BICEP_CURL, "Curl bicipiti", "Mettiti di lato, busto e braccio inquadrati",
            mainAngle = { angle(it.shoulder, it.elbow, it.wrist) },
            restThreshold = 150f, peakThreshold = 55f, partialMargin = 35f,
            partialCue = "Porta il peso fino in alto",
            rules = listOf(
                FormRule("elbow", "Tieni il gomito fermo vicino al busto") { angle(it.hip, it.shoulder, it.elbow) > 35f },
            ),
            keyPoints = pts(ARM_L, ARM_R),
        ),
        ExerciseSpec(
            ExerciseKind.LUNGE, "Affondi", "Mettiti di lato, corpo intero inquadrato",
            mainAngle = { angle(it.hip, it.knee, it.ankle) },
            restThreshold = 160f, peakThreshold = 105f, partialMargin = 25f,
            partialCue = "Scendi di più con il ginocchio posteriore",
            rules = listOf(
                FormRule("torso", "Busto dritto") { angleFromVertical(it.hip, it.shoulder) > 30f },
            ),
            keyPoints = pts(LEG_L, LEG_R),
        ),
        ExerciseSpec(
            ExerciseKind.SHOULDER_PRESS, "Lento avanti", "Mettiti di fronte, busto e braccia inquadrati",
            sideMode = Side.BOTH, peakIsLow = false,
            mainAngle = {
                (angle(it.world[Lm.L_SHOULDER], it.world[Lm.L_ELBOW], it.world[Lm.L_WRIST]) +
                    angle(it.world[Lm.R_SHOULDER], it.world[Lm.R_ELBOW], it.world[Lm.R_WRIST])) / 2
            },
            restThreshold = 95f, peakThreshold = 160f, partialMargin = 30f,
            partialCue = "Distendi completamente le braccia",
            keyPoints = pts(ARM_L, ARM_R),
        ),
        ExerciseSpec(
            ExerciseKind.LATERAL_RAISE, "Alzate laterali", "Mettiti di fronte, busto e braccia inquadrati",
            sideMode = Side.BOTH, peakIsLow = false,
            mainAngle = {
                (angle(it.world[Lm.L_HIP], it.world[Lm.L_SHOULDER], it.world[Lm.L_ELBOW]) +
                    angle(it.world[Lm.R_HIP], it.world[Lm.R_SHOULDER], it.world[Lm.R_ELBOW])) / 2
            },
            restThreshold = 30f, peakThreshold = 75f, partialMargin = 20f,
            partialCue = "Sali fino all'altezza delle spalle",
            rules = listOf(
                FormRule("too_high", "Non salire oltre le spalle") {
                    (angle(it.world[Lm.L_HIP], it.world[Lm.L_SHOULDER], it.world[Lm.L_ELBOW]) +
                        angle(it.world[Lm.R_HIP], it.world[Lm.R_SHOULDER], it.world[Lm.R_ELBOW])) / 2 > 110f
                },
            ),
            keyPoints = pts(ARM_L, ARM_R),
        ),
        ExerciseSpec(
            ExerciseKind.DEADLIFT, "Stacco", "Mettiti di lato, corpo intero inquadrato",
            mainAngle = { angle(it.shoulder, it.hip, it.knee) },
            restThreshold = 165f, peakThreshold = 110f, partialMargin = 25f,
            partialCue = "Porta i fianchi più indietro",
            keyPoints = pts(LEG_L, LEG_R),
        ),
        ExerciseSpec(
            ExerciseKind.PLANK, "Plank", "Telefono a terra di lato, corpo intero inquadrato",
            mainAngle = { angle(it.shoulder, it.hip, it.ankle) },
            isHold = true,
            rules = listOf(
                FormRule("hips", "Bacino in linea con spalle e caviglie") { angle(it.shoulder, it.hip, it.ankle) < 160f },
            ),
            keyPoints = pts(BODY_L, BODY_R),
        ),
    ).associateBy { it.kind }

    private val KEYWORDS: List<Pair<ExerciseKind, List<String>>> = listOf(
        ExerciseKind.PLANK to listOf("plank"),
        ExerciseKind.LATERAL_RAISE to listOf("alzate laterali", "alzata laterale", "lateral raise"),
        ExerciseKind.SHOULDER_PRESS to listOf("lento avanti", "military", "shoulder press", "overhead press", "spinte sopra la testa"),
        ExerciseKind.DEADLIFT to listOf("stacc", "deadlift", "hip hinge", "rdl", "good morning"),
        ExerciseKind.LUNGE to listOf("affond", "lunge", "split squat"),
        ExerciseKind.SQUAT to listOf("squat", "accosciat"),
        ExerciseKind.PUSH_UP to listOf("piegament", "push-up", "push up", "pushup", "flessioni sulle braccia"),
        ExerciseKind.BICEP_CURL to listOf("curl"),
    )

    /** Riconosce l'esercizio dal campo `exercise` oppure da titolo/dettaglio. null = non supportato dal coach. */
    fun detect(item: PlanItem): ExerciseSpec? {
        item.exercise?.let { ex ->
            runCatching { ExerciseKind.valueOf(ex.trim().uppercase(Locale.ROOT)) }.getOrNull()?.let { return all[it] }
        }
        val text = "${item.title} ${item.detail.orEmpty()}".lowercase(Locale.ITALIAN)
        return KEYWORDS.firstOrNull { (_, words) -> words.any { it in text } }?.let { all[it.first] }
    }

    data class Target(val sets: Int, val reps: Int?, val holdSec: Int?, val restSec: Int)

    private val SETS_REPS = Regex("""(\d+)\s*[x×]\s*(\d+)\s*(s|sec|secondi|")?""", RegexOption.IGNORE_CASE)

    /** Serie e ripetizioni dai campi espliciti o da un tag tipo "4x10" / "3x30s". */
    fun target(item: PlanItem, spec: ExerciseSpec): Target {
        val m = SETS_REPS.find("${item.tag.orEmpty()} ${item.detail.orEmpty()}")
        val sets = item.sets ?: m?.groupValues?.get(1)?.toIntOrNull() ?: 3
        val n = m?.groupValues?.get(2)?.toIntOrNull()
        val isSeconds = m?.groupValues?.get(3)?.isNotEmpty() == true
        return if (spec.isHold) {
            Target(sets.coerceIn(1, 10), null, item.holdSec ?: n?.takeIf { isSeconds || it >= 15 } ?: 30, item.restSec ?: 45)
        } else {
            Target(sets.coerceIn(1, 10), item.reps ?: n?.takeIf { !isSeconds } ?: 10, null, item.restSec ?: 60)
        }
    }
}

package com.alfred.app.voice

import com.alfred.app.data.VoiceProfile
import org.json.JSONObject
import kotlin.math.sqrt

/**
 * Verifica del parlante con gli x-vector di Vosk (vosk-model-spk).
 * Con uno SpeakerModel collegato, ogni risultato finale del Recognizer contiene:
 *   "spk": [128 float], "spk_frames": N   (N frame da 10 ms di voce usati per calcolarlo)
 *
 * Taratura (vedi README, sezione "Taratura della voce"):
 *  - soglia = il campione PEGGIORE della registrazione meno un margine fisso, con un tetto. Prima era
 *    "media − 2σ" su 3-5 campioni detti tutti insieme, nella stessa stanza: quasi identici, σ minuscola, soglia
 *    a ridosso della media (fino a 0,85) → nell'uso reale (altra distanza, rumore, tono) la voce del
 *    proprietario restava sempre sotto;
 *  - l'impronta dei comandi si adatta piano alle condizioni reali con i comandi accettati con margine (adapt);
 *  - impronta principale = media pesata degli x-vector delle FRASI LUNGHE;
 *  - soglia dei comandi = calibrata su COMANDI BREVI DI VERIFICA detti in registrazione e NON usati
 *    per costruire l'impronta: hanno la stessa durata dei comandi reali, quindi la soglia è realistica.
 *    (Calibrare sui campioni stessi dell'impronta dà similarità gonfiate → soglia troppo alta →
 *    la tua voce viene respinta quasi sempre.)
 *  - soglia di "Alfred" = leave-one-out sulle pronunce di "Alfred" (ognuna confrontata con la media delle altre).
 */
object SpeakerVerifier {

    /** Minimo per un x-vector su "Alfred" (≈0,3 s di voce). */
    const val MIN_FRAMES = 30
    /** Minimo per una frase di registrazione (≈2,5 s di voce, anche sommando più segmenti). */
    const val MIN_PHRASE_FRAMES = 250
    /** Sotto questa durata un comando non è affidabile: vale il controllo fatto su "Alfred". */
    const val MIN_COMMAND_FRAMES = 100

    class Embedding(val vector: FloatArray, val frames: Int)

    fun extract(result: JSONObject): Embedding? {
        val arr = result.optJSONArray("spk") ?: return null
        val frames = result.optInt("spk_frames", 0)
        val v = FloatArray(arr.length()) { arr.optDouble(it, 0.0).toFloat() }
        if (v.isEmpty()) return null
        return Embedding(normalize(v), frames)
    }

    /**
     * Unisce due segmenti della STESSA frase (Vosk spezza la frase alle pause):
     * media pesata per durata, frame sommati.
     */
    fun merge(a: Embedding?, b: Embedding): Embedding {
        if (a == null) return b
        val total = (a.frames + b.frames).coerceAtLeast(1)
        val v = FloatArray(a.vector.size) { i -> (a.vector[i] * a.frames + b.vector[i] * b.frames) / total }
        return Embedding(normalize(v), a.frames + b.frames)
    }

    fun cosine(a: FloatArray, b: FloatArray): Float {
        if (a.size != b.size) return 0f
        var dot = 0.0; var na = 0.0; var nb = 0.0
        for (i in a.indices) {
            dot += a[i] * b[i]; na += a[i] * a[i]; nb += b[i] * b[i]
        }
        if (na == 0.0 || nb == 0.0) return 0f
        return (dot / (sqrt(na) * sqrt(nb))).toFloat()
    }

    /** Punteggio sulla wake word (impronta "Alfred"). */
    fun scoreWake(e: Embedding, profile: VoiceProfile): Float =
        cosine(e.vector, profile.centroid.toFloatArray())

    /** Punteggio su un comando: usa l'impronta delle frasi se c'è, altrimenti quella di "Alfred". */
    fun scoreCommand(e: Embedding, profile: VoiceProfile): Float =
        cosine(e.vector, (profile.phraseCentroid ?: profile.centroid).toFloatArray())

    /** Media degli x-vector pesata per la durata (una frase da 5 s conta più di una da 2,5 s). */
    fun centroid(samples: List<Embedding>): FloatArray {
        require(samples.isNotEmpty())
        val dim = samples.first().vector.size
        val total = samples.sumOf { it.frames }.toFloat().coerceAtLeast(1f)
        val mean = FloatArray(dim)
        samples.forEach { s ->
            val w = s.frames / total
            for (i in 0 until dim) mean[i] += s.vector[i] * w
        }
        return normalize(mean)
    }

    /**
     * Soglia = similarità più bassa vista in registrazione meno [MARGIN], limitata a [lo, hi].
     * Il margine fisso copre la differenza tra la registrazione (silenzio, vicino al telefono) e l'uso vero;
     * pochi campioni non bastano a stimarla con la deviazione standard.
     */
    fun thresholdOf(sims: List<Float>, lo: Float, hi: Float): Float {
        if (sims.isEmpty()) return lo
        return ((sims.minOrNull() ?: lo) - MARGIN).coerceIn(lo, hi)
    }

    /**
     * Adatta l'impronta dei comandi a un comando ACCETTATO con margine (non al limite: niente deriva verso
     * altre voci). Peso piccolo: dopo una decina di comandi l'impronta tiene conto delle condizioni reali.
     */
    fun adapt(profile: VoiceProfile, e: Embedding): VoiceProfile {
        val c = (profile.phraseCentroid ?: return profile).toFloatArray()
        val v = FloatArray(c.size) { i -> c[i] * (1 - ADAPT_WEIGHT) + e.vector[i] * ADAPT_WEIGHT }
        return profile.copy(phraseCentroid = normalize(v).toList(), adaptations = profile.adaptations + 1)
    }

    /** Similarità leave-one-out: ogni campione contro la media degli ALTRI (niente auto-confronto). */
    fun leaveOneOut(samples: List<Embedding>): List<Float> =
        if (samples.size < 2) emptyList()
        else samples.indices.map { i -> cosine(samples[i].vector, centroid(samples.filterIndexed { j, _ -> j != i })) }

    data class Calibration(val profile: VoiceProfile, val verifySims: List<Float>)

    fun buildProfile(phrases: List<Embedding>, verify: List<Embedding>, wakeWords: List<Embedding>): Calibration {
        val wakeC = centroid(wakeWords)
        val wakeThr = thresholdOf(leaveOneOut(wakeWords), WAKE_MIN, WAKE_MAX)

        val phraseC = phrases.takeIf { it.isNotEmpty() }?.let { centroid(it) }
        val verifySims = phraseC?.let { c -> verify.map { cosine(it.vector, c) } }.orEmpty()
        val cmdThr = when {
            verifySims.size >= 2 -> thresholdOf(verifySims, CMD_MIN, CMD_MAX)
            phrases.size >= 2 -> thresholdOf(leaveOneOut(phrases), CMD_MIN, CMD_MAX)
            else -> 0.5f
        }
        val quality = when {
            verifySims.isEmpty() -> "unknown"
            verifySims.average() >= 0.55 && (verifySims.minOrNull() ?: 0f) >= 0.40f -> "good"
            verifySims.average() >= 0.40 -> "fair"
            else -> "poor"
        }
        return Calibration(
            VoiceProfile(
                centroid = wakeC.toList(),
                samples = wakeWords.size,
                calibratedThreshold = wakeThr,
                phraseCentroid = phraseC?.toList(),
                phraseSamples = phrases.size,
                phraseThreshold = cmdThr,
                phraseSeconds = phrases.sumOf { it.frames } / 100f,
                verifySamples = verify.size,
                quality = quality,
            ),
            verifySims,
        )
    }

    private const val WAKE_MIN = 0.25f
    const val WAKE_MAX = 0.55f
    private const val CMD_MIN = 0.30f
    const val CMD_MAX = 0.60f
    private const val MARGIN = 0.10f
    private const val ADAPT_WEIGHT = 0.08f
    /** Un comando adatta l'impronta solo se supera la soglia di almeno tanto e dura almeno 2 s. */
    const val ADAPT_MARGIN = 0.05f
    const val ADAPT_MIN_FRAMES = 200

    private fun normalize(v: FloatArray): FloatArray {
        var n = 0.0
        for (x in v) n += x * x
        n = sqrt(n)
        return if (n == 0.0) v else FloatArray(v.size) { (v[it] / n).toFloat() }
    }
}

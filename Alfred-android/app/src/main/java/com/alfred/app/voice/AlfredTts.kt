package com.alfred.app.voice

import android.content.Context
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.speech.tts.Voice
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.Locale
import java.util.UUID

/** Una voce selezionabile nelle Impostazioni. */
data class VoiceOption(
    /** Nome tecnico del motore TTS (es. "it-it-x-itb-local"): è ciò che si salva. */
    val name: String,
    val label: String,
    val offline: Boolean,
    val highQuality: Boolean,
)

/**
 * Wrapper TTS:
 *  - voce, velocità e tono configurabili (anche prima che il motore sia pronto);
 *  - callback di inizio/fine parlato (per mettere in pausa il microfono) e di fine per singola frase
 *    (per aprire il microfono solo DOPO il saluto "Ciao …, come posso aiutarti?").
 */
class AlfredTts(
    context: Context,
    private val onSpeaking: (Boolean) -> Unit = {},
    private val onUtteranceDone: (String) -> Unit = {},
) : TextToSpeech.OnInitListener {

    private val tts = TextToSpeech(context.applicationContext, this)
    private val _ready = MutableStateFlow(false)
    val ready: StateFlow<Boolean> = _ready.asStateFlow()

    private var voiceName: String? = null
    private var rate = 1.0f
    private var pitch = 1.0f

    override fun onInit(status: Int) {
        if (status != TextToSpeech.SUCCESS) return
        tts.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) = onSpeaking(true)
            override fun onDone(utteranceId: String?) {
                onSpeaking(false)
                utteranceId?.let(onUtteranceDone)
            }
            @Deprecated("Deprecated in Java")
            override fun onError(utteranceId: String?) {
                onSpeaking(false)
                utteranceId?.let(onUtteranceDone)
            }
            override fun onError(utteranceId: String?, errorCode: Int) {
                onSpeaking(false)
                utteranceId?.let(onUtteranceDone)
            }
        })
        applyConfig()
        _ready.value = true
    }

    /** Voce (null = predefinita del sistema), velocità e tono (1.0 = normali). */
    fun configure(voiceName: String?, rate: Float, pitch: Float) {
        this.voiceName = voiceName
        this.rate = rate.coerceIn(0.5f, 2.0f)
        this.pitch = pitch.coerceIn(0.5f, 2.0f)
        if (_ready.value) applyConfig()
    }

    private fun applyConfig() {
        tts.language = Locale.ITALIAN
        val chosen = voiceName?.let { n -> runCatching { tts.voices }.getOrNull()?.firstOrNull { it.name == n } }
        if (chosen != null) tts.voice = chosen
        tts.setSpeechRate(rate)
        tts.setPitch(pitch)
    }

    /** Voci italiane installate (quelle da scaricare non vengono mostrate). */
    fun italianVoices(): List<VoiceOption> {
        val all = runCatching { tts.voices }.getOrNull().orEmpty()
            .filter { it.locale.language == "it" }
            .filterNot { TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED in it.features }
            .sortedWith(compareBy<Voice>({ it.isNetworkConnectionRequired }, { it.name }))
        return all.mapIndexed { i, v -> VoiceOption(v.name, labelFor(v, i), !v.isNetworkConnectionRequired, v.quality >= Voice.QUALITY_HIGH) }
    }

    /** "it-it-x-itb-local" → "Voce B"; altri motori → "Voce 1, 2…". */
    private fun labelFor(v: Voice, index: Int): String {
        val code = GOOGLE_NAME.find(v.name)?.groupValues?.get(1)
        val base = code?.let { "Voce ${it.last().uppercaseChar()}" } ?: "Voce ${index + 1}"
        val region = v.locale.country.takeIf { it.isNotBlank() && it != "IT" }?.let { " ($it)" } ?: ""
        return base + region
    }

    /** @return l'id della frase, notificato a onUtteranceDone quando finisce. */
    fun speak(text: String, utteranceId: String = UUID.randomUUID().toString(), flush: Boolean = false): String? {
        if (!_ready.value || text.isBlank()) return null
        tts.speak(text, if (flush) TextToSpeech.QUEUE_FLUSH else TextToSpeech.QUEUE_ADD, null, utteranceId)
        return utteranceId
    }

    fun stop() = tts.stop()

    fun shutdown() {
        tts.stop()
        tts.shutdown()
    }

    companion object {
        private val GOOGLE_NAME = Regex("""-x-([a-z]{3})-(local|network)$""")

        /** Il saluto all'attivazione, con il carattere di Alfred: agli adulti "signore"/"signora" e del Lei. */
        fun greeting(name: String, addressAs: String = "signore"): String = when {
            addressAs == "nome" && name.isNotBlank() -> "Dimmi, ${name.trim()}. Come posso aiutarti?"
            addressAs == "nome" -> "Dimmi, come posso aiutarti?"
            addressAs == "signora" -> "Signora, come posso aiutarla?"
            else -> "Signore, come posso aiutarla?"
        }

        /** Detto se la risposta tarda: così si sa che ha capito e ci sta lavorando. */
        fun filler(addressAs: String, n: Int): String = when (addressAs) {
            "nome" -> listOf("Un attimo.", "Ci guardo subito.", "Arrivo.")
            "signora" -> listOf("Un momento, signora.", "Subito, signora.", "Ci guardo, signora.")
            else -> listOf("Un momento, signore.", "Subito, signore.", "Ci guardo, signore.")
        }[Math.floorMod(n, 3)]

        /** Congedo quando chiudi la conversazione ("grazie", "basta così"). */
        fun goodbye(addressAs: String): String = when (addressAs) {
            "nome" -> "Va bene, a dopo."
            "signora" -> "Prego, signora."
            else -> "Prego, signore."
        }
    }
}

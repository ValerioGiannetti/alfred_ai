package com.alfred.app.voice

import android.content.Context
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.speech.tts.TextToSpeech
import android.util.Log
import android.speech.tts.UtteranceProgressListener
import android.speech.tts.Voice
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.File
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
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
 *  - voce del SERVER (Google Chirp 3 HD, backend tts.py) se configurata: frase per frase, parla appena è pronta
 *    la prima e intanto scarica le altre; se il server non risponde, la voce di Android (mai muto);
 *  - voce, velocità e tono configurabili (anche prima che il motore sia pronto);
 *  - callback di inizio/fine parlato (per mettere in pausa il microfono) e di fine per singola frase
 *    (per aprire il microfono solo DOPO il saluto "Ciao …, come posso aiutarti?").
 */
class AlfredTts(
    private val context: Context,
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

    // ---------------- voce del server (Google) ----------------
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var cloudBase: String? = null
    private var cloudToken: String = ""
    private var cloudVoice: String? = null
    private var cloudOn = false
    /** Dopo un errore del server si usa la voce di Android per un po', senza riprovare a ogni frase. */
    private var cloudPausedUntil = 0L
    private val queue = ArrayDeque<Pair<String, String>>()       // (id, testo) da dire con la voce del server
    private var worker: Job? = null
    private var player: MediaPlayer? = null

    /** Voce del server: [enabled] = scelta dell'utente; [serverUrl] e [token] come per la chat. */
    fun configureCloud(enabled: Boolean, serverUrl: String, token: String, voice: String?) {
        cloudOn = enabled
        cloudBase = com.alfred.app.ui.components.ModelFiles.base(serverUrl)
        cloudToken = token
        cloudVoice = voice?.takeIf { it.isNotBlank() }
    }

    private fun cloudUsable() = cloudOn && cloudBase != null && cloudToken.isNotEmpty() &&
        System.currentTimeMillis() >= cloudPausedUntil

    /** @return l'id della frase, notificato a onUtteranceDone quando finisce. */
    fun speak(text: String, utteranceId: String = UUID.randomUUID().toString(), flush: Boolean = false): String? {
        if (text.isBlank()) return null
        if (cloudUsable()) {
            if (flush) stopCloud()
            if (flush) tts.stop()
            queue.addLast(utteranceId to text)
            if (worker?.isActive != true) worker = scope.launch { drain() }
            return utteranceId
        }
        if (!_ready.value) return null
        tts.speak(text, if (flush) TextToSpeech.QUEUE_FLUSH else TextToSpeech.QUEUE_ADD, null, utteranceId)
        return utteranceId
    }

    /** Dice le frasi in coda con la voce del server, una dopo l'altra. */
    private suspend fun drain() {
        while (queue.isNotEmpty()) {
            val (id, text) = queue.removeFirst()
            val sentences = splitSentences(text)
            // scarica in anticipo: mentre parla la prima frase arrivano le successive
            val audio: List<Deferred<ByteArray?>> = sentences.map { s -> scope.async(Dispatchers.IO) { fetch(s) } }
            onSpeaking(true)
            var i = 0
            while (i < sentences.size) {
                val bytes = audio[i].await()
                if (bytes == null) {
                    // il server non risponde: il resto con la voce di Android (stesso id, stessa fine)
                    cloudPausedUntil = System.currentTimeMillis() + CLOUD_PAUSE_MS
                    audio.drop(i + 1).forEach { it.cancel() }
                    val rest = sentences.drop(i).joinToString(" ")
                    onSpeaking(false)
                    if (_ready.value) tts.speak(rest, TextToSpeech.QUEUE_ADD, null, id) else onUtteranceDone(id)
                    // anche quello che resta in coda va alla voce di Android
                    while (queue.isNotEmpty()) {
                        val (qid, qtext) = queue.removeFirst()
                        if (_ready.value) tts.speak(qtext, TextToSpeech.QUEUE_ADD, null, qid) else onUtteranceDone(qid)
                    }
                    return
                }
                play(bytes)
                i++
            }
            onSpeaking(false)
            onUtteranceDone(id)
        }
    }

    private suspend fun fetch(sentence: String): ByteArray? = withContext(Dispatchers.IO) {
        val base = cloudBase ?: return@withContext null
        val body = JSONObject().put("text", sentence).put("rate", rate.toDouble())
        cloudVoice?.let { body.put("voice", it) }
        runCatching {
            http.newCall(Request.Builder().url("$base/voice/tts").header("Authorization", "Bearer $cloudToken")
                .post(body.toString().toRequestBody("application/json".toMediaType())).build()).execute().use { r ->
                if (!r.isSuccessful) {
                    Log.w(TAG, "Voce del server: HTTP ${r.code}")
                    null
                } else r.body?.bytes()
            }
        }.onFailure { Log.w(TAG, "Voce del server non raggiungibile: ${it.message}") }.getOrNull()
    }

    private suspend fun play(bytes: ByteArray) {
        val f = File(context.cacheDir, "alfred-voce-${System.nanoTime()}.mp3")
        withContext(Dispatchers.IO) { f.writeBytes(bytes) }
        try {
            suspendCancellableCoroutine { cont ->
                val mp = MediaPlayer()
                player = mp
                mp.setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                mp.setOnCompletionListener { if (cont.isActive) cont.resume(Unit) }
                mp.setOnErrorListener { _, _, _ -> if (cont.isActive) cont.resume(Unit); true }
                runCatching {
                    mp.setDataSource(f.absolutePath)
                    mp.prepare()
                    mp.start()
                }.onFailure { if (cont.isActive) cont.resume(Unit) }
                cont.invokeOnCancellation { runCatching { mp.stop() } }
            }
        } finally {
            player?.release()
            player = null
            f.delete()
        }
    }

    private fun stopCloud() {
        queue.clear()
        worker?.cancel()
        worker = null
        runCatching { player?.stop() }
        player?.release()
        player = null
    }

    fun stop() {
        val wasCloud = worker?.isActive == true
        stopCloud()
        tts.stop()
        if (wasCloud) onSpeaking(false)
    }

    fun shutdown() {
        stopCloud()
        tts.stop()
        tts.shutdown()
    }

    companion object {
        private const val TAG = "AlfredVoice"
        private const val CLOUD_PAUSE_MS = 5 * 60_000L
        private val http = OkHttpClient.Builder().callTimeout(8, TimeUnit.SECONDS).build()

        /** Frasi da chiedere una alla volta al server: la prima corta, così Alfred comincia subito a parlare. */
        fun splitSentences(text: String): List<String> {
            val parts = text.trim().split(Regex("(?<=[.!?…;:])\\s+")).map { it.trim() }.filter { it.isNotEmpty() }
            val out = mutableListOf<String>()
            for (p in parts) {
                if (out.isNotEmpty() && out.size > 1 && (out.last().length + p.length) < 180) out[out.size - 1] = out.last() + " " + p
                else out += p
            }
            return out.flatMap { s -> if (s.length <= 500) listOf(s) else s.chunked(500) }
        }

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

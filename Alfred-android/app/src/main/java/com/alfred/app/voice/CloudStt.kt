package com.alfred.app.voice

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.util.Log
import com.alfred.app.data.AppSettings
import com.alfred.app.ui.components.ModelFiles
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.util.concurrent.TimeUnit

/**
 * Microfono per il comando vocale: Vosk legge da qui (decide quando hai finito di parlare e controlla la tua voce)
 * e intanto l'audio si conserva, per mandarlo al server e trascriverlo con Whisper (molto più preciso sull'italiano).
 * Audio PCM 16 kHz, mono, 16 bit; si tengono al massimo [maxBytes] (oltre, si scarta l'inizio non serve: un comando
 * dura pochi secondi).
 */
class TeeMicStream(
    private val maxBytes: Int = 30 * 32_000,
    /** true = mentre Alfred parla (barge-in): sorgente «chiamata» con cancellazione dell'eco e del rumore, così il
     *  microfono sente il meno possibile la voce di Alfred dall'altoparlante. */
    echoCancel: Boolean = false,
) : InputStream() {
    private val record: AudioRecord
    private val buffer = ByteArrayOutputStream()
    @Volatile private var closed = false
    private var aec: android.media.audiofx.AcousticEchoCanceler? = null
    private var ns: android.media.audiofx.NoiseSuppressor? = null

    init {
        val min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val source = if (echoCancel) MediaRecorder.AudioSource.VOICE_COMMUNICATION
            else MediaRecorder.AudioSource.VOICE_RECOGNITION
        @SuppressLint("MissingPermission")   // il servizio parte solo con il permesso del microfono
        val r = AudioRecord(source, RATE, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT, maxOf(min, RATE / 5 * 2) * 2)
        record = r
        if (echoCancel) {
            if (android.media.audiofx.AcousticEchoCanceler.isAvailable()) {
                aec = android.media.audiofx.AcousticEchoCanceler.create(r.audioSessionId)?.apply { enabled = true }
            }
            if (android.media.audiofx.NoiseSuppressor.isAvailable()) {
                ns = android.media.audiofx.NoiseSuppressor.create(r.audioSessionId)?.apply { enabled = true }
            }
            Log.i("AlfredVoice", "Barge-in: cancellazione dell'eco ${if (aec != null) "attiva" else "non disponibile"}")
        }
        record.startRecording()
    }

    override fun read(): Int {
        val b = ByteArray(1)
        return if (read(b, 0, 1) <= 0) -1 else b[0].toInt() and 0xff
    }

    override fun read(b: ByteArray, off: Int, len: Int): Int {
        if (closed) return -1
        val n = record.read(b, off, len)
        if (n <= 0) return if (closed) -1 else 0
        synchronized(buffer) { if (buffer.size() + n <= maxBytes) buffer.write(b, off, n) }
        return n
    }

    /** L'audio registrato finora. */
    fun pcm(): ByteArray = synchronized(buffer) { buffer.toByteArray() }

    override fun close() {
        if (closed) return
        closed = true
        runCatching { record.stop() }
        aec?.release()
        ns?.release()
        record.release()
    }

    companion object {
        const val RATE = 16_000
    }
}

/**
 * Trascrizione del comando sul server (POST /voice/transcribe → Whisper di Groq). Ritorna null se non si può
 * (rete, server, timeout): allora resta il testo di Vosk.
 */
object CloudStt {
    private val http = OkHttpClient.Builder().callTimeout(6, TimeUnit.SECONDS).build()

    suspend fun transcribe(settings: AppSettings, pcm: ByteArray): String? = withContext(Dispatchers.IO) {
        val base = ModelFiles.base(settings.serverUrl) ?: return@withContext null
        if (settings.authToken.isEmpty() || pcm.size < 16_000) return@withContext null
        runCatching {
            http.newCall(Request.Builder().url("$base/voice/transcribe")
                .header("Authorization", "Bearer ${settings.authToken}")
                .post(pcm.toRequestBody("application/octet-stream".toMediaType())).build()).execute().use { r ->
                if (!r.isSuccessful) {
                    Log.w("AlfredVoice", "Trascrizione sul server: HTTP ${r.code}")
                    return@runCatching null
                }
                JSONObject(r.body?.string() ?: "{}").optString("text").trim().ifEmpty { null }
            }
        }.onFailure { Log.w("AlfredVoice", "Trascrizione sul server non riuscita: ${it.message}") }.getOrNull()
    }
}

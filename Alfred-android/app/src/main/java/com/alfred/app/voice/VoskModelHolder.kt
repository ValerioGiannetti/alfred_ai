package com.alfred.app.voice

import android.content.Context
import android.util.Log
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.vosk.Model
import org.vosk.SpeakerModel
import org.vosk.android.StorageService

/**
 * Modelli Vosk (cartelle in app/src/main/assets/, vedi scripts/download_vosk_model.sh):
 *  - model-en  : usato SOLO per la wake word, perché "alfred" è nel suo vocabolario
 *  - model-it  : trascrizione dei comandi in italiano
 *  - model-spk : riconoscimento del parlante (x-vector), per rispondere solo alla tua voce
 * Ogni cartella deve contenere un file "uuid" (StorageService.sync lo usa per sapere se ri-estrarla).
 */
class VoskModels(
    val wake: Model,
    /** true se la wake word usa il modello inglese (match esatto di "alfred"). */
    val wakeIsEnglish: Boolean,
    val command: Model,
    val speaker: SpeakerModel?,
)

object VoskModelHolder {
    private const val TAG = "VoskModels"
    @Volatile private var models: VoskModels? = null
    private val mutex = Mutex()

    suspend fun get(context: Context): VoskModels = models ?: mutex.withLock {
        models ?: load(context.applicationContext).also { models = it }
    }

    private suspend fun load(context: Context): VoskModels = withContext(Dispatchers.IO) {
        val command = Model(StorageService.sync(context, "model-it", "vosk-model-it"))
        val en = runCatching { Model(StorageService.sync(context, "model-en", "vosk-model-en")) }
            .onFailure { Log.w(TAG, "model-en assente: la wake word userà il modello italiano", it) }
            .getOrNull()
        val spk = runCatching { SpeakerModel(StorageService.sync(context, "model-spk", "vosk-model-spk")) }
            .onFailure { Log.w(TAG, "model-spk assente: verifica della voce disabilitata", it) }
            .getOrNull()
        VoskModels(wake = en ?: command, wakeIsEnglish = en != null, command = command, speaker = spk)
    }
}

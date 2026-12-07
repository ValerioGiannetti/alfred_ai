package com.alfred.app.voice

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

enum class ListenState {
    /** Servizio spento. */
    OFF,
    /** Caricamento/estrazione modelli Vosk. */
    LOADING,
    /** In attesa della parola "Alfred". */
    WAKE,
    /** "Alfred" rilevato dalla tua voce: sta ascoltando il comando. */
    COMMAND,
    /** Pausa mentre il TTS parla (evita di sentirsi da solo). */
    SPEAKING,
    /** Registrazione dell'impronta vocale. */
    ENROLLING,
    /** Prova del riconoscimento: misura la voce senza eseguire comandi. */
    TESTING,
    ERROR,
}

/** Esito dell'ultimo tentativo di attivazione, utile per tarare le soglie. */
data class VoiceCheck(
    val wordConfidence: Float,
    /** null se la verifica della voce non era attiva o non c'era x-vector. */
    val speakerScore: Float?,
    val accepted: Boolean,
    val reason: String,
    val ts: Long = System.currentTimeMillis(),
)

enum class EnrollStage { PHRASES, VERIFY, WAKE_WORD }

data class EnrollProgress(
    val done: Int,
    val total: Int,
    val message: String,
    val finished: Boolean = false,
    val stage: EnrollStage = EnrollStage.PHRASES,
    /** Frase da leggere ad alta voce (fasi PHRASES e VERIFY). */
    val phrase: String? = null,
    /** Fase PHRASES: secondi di voce raccolti per la frase corrente (anche su più segmenti). */
    val phraseSeconds: Float = 0f,
)

object ListenerStateBus {
    private val _state = MutableStateFlow(ListenState.OFF)
    val state: StateFlow<ListenState> = _state.asStateFlow()

    /** Ultima trascrizione parziale del comando (per mostrarla in UI). */
    private val _partial = MutableStateFlow("")
    val partial: StateFlow<String> = _partial.asStateFlow()

    private val _lastCheck = MutableStateFlow<VoiceCheck?>(null)
    val lastCheck: StateFlow<VoiceCheck?> = _lastCheck.asStateFlow()

    private val _enroll = MutableStateFlow<EnrollProgress?>(null)
    val enroll: StateFlow<EnrollProgress?> = _enroll.asStateFlow()

    internal fun set(s: ListenState) { _state.value = s }
    internal fun setPartial(text: String) { _partial.value = text }
    internal fun setCheck(c: VoiceCheck) { _lastCheck.value = c }
    internal fun clearCheck() { _lastCheck.value = null }
    internal fun setEnroll(p: EnrollProgress?) { _enroll.value = p }
}

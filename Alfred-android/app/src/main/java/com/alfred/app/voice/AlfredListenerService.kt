package com.alfred.app.voice

import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioManager
import android.media.ToneGenerator
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import androidx.core.app.ServiceCompat
import com.alfred.app.container
import com.alfred.app.data.AppSettings
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONArray
import org.json.JSONObject
import org.vosk.Recognizer
import org.vosk.android.RecognitionListener
import org.vosk.android.SpeechService
import org.vosk.android.SpeechStreamService

/**
 * Servizio in foreground (tipo "microphone") sempre in ascolto.
 *
 *   WAKE    -> modello INGLESE con grammatica ["alfred","[unk]"] + SpeakerModel.
 *              Si attiva SOLO se l'enunciato è esattamente "alfred" (nient'altro prima/dopo),
 *              con confidenza >= soglia, durata plausibile e, se attiva, voce = impronta registrata.
 *   COMMAND -> modello ITALIANO a vocabolario completo + SpeakerModel: trascrive fino al silenzio,
 *              ricontrolla la voce e invia chat.message (source = "voice"), poi torna in WAKE.
 *   ENROLL  -> come WAKE, ma raccoglie gli x-vector di N pronunce di "alfred" e crea l'impronta.
 *   SPEAKING-> mentre il TTS legge la risposta. Con «Interrompi Alfred mentre parla» (barge-in) il microfono resta
 *              acceso con la cancellazione dell'eco e ascolta solo «alfred» e «stop» (anche «basta»/«zitto» se il
 *              modello della parola d'attivazione è quello italiano): «alfred» → smette e ti ascolta, «stop» → smette.
 *              Senza barge-in il microfono è in pausa.
 *   SEGUITO -> conversazione continua: finita la risposta a voce, torna in COMMAND senza saluto per qualche
 *              secondo, così si può continuare senza ridire "Alfred". "Grazie" / "basta così" chiudono.
 */
class AlfredListenerService : Service(), RecognitionListener {

    private enum class Mode { WAKE, COMMAND, ENROLL, TEST }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val mainHandler = Handler(Looper.getMainLooper())

    private var models: VoskModels? = null
    private var recognizer: Recognizer? = null
    private var speechService: SpeechService? = null
    /** Comando con trascrizione precisa: Vosk legge da [micTee], che intanto conserva l'audio per il server. */
    private var streamService: SpeechStreamService? = null
    private var micTee: TeeMicStream? = null
    /** "Un momento, signore" se la risposta a un comando vocale tarda. */
    private var fillerJob: Job? = null
    private var fillerCount = 0
    private var mode = Mode.WAKE
    private var settings = AppSettings()
    private var pendingAction: String? = null
    /** true solo quando il recognizer del comando è davvero partito (scarta risultati "stale"). */
    private var commandListening = false
    private var commandTimeout: Job? = null
    private var enrollTimeout: Job? = null
    private val phraseSamples = mutableListOf<SpeakerVerifier.Embedding>()
    private val wakeSamples = mutableListOf<SpeakerVerifier.Embedding>()
    private val verifySamples = mutableListOf<SpeakerVerifier.Embedding>()
    /** Frase corrente: Vosk la spezza alle pause, i segmenti si uniscono qui. */
    private var phraseBuffer: SpeakerVerifier.Embedding? = null
    private var phraseWords = 0
    private var testTimeout: Job? = null
    /** Id della frase di saluto in corso: alla fine si apre il microfono. */
    private var pendingGreetingId: String? = null
    private var greetingFallback: Job? = null
    private var enrollStage = EnrollStage.PHRASES
    private var enrollAcceptFrom = 0L
    private var tts: AlfredTts? = null
    /** Risposte a voce ancora da leggere: finite tutte, si apre l'ascolto di seguito. */
    private val replyIds = mutableSetOf<String>()
    private var followUpJob: Job? = null
    /** true quando il comando in corso è il "seguito" di una conversazione (niente "Alfred" prima). */
    private var followUp = false
    /** true appena l'utente ha cominciato a parlare nel comando in corso (il tempo si allunga). */
    private var heardSpeech = false
    private var tone: ToneGenerator? = null
    /** true mentre il microfono ascolta «alfred»/«stop» durante la voce di Alfred (barge-in). */
    private var bargeActive = false
    private var bargeEnd: Job? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        tone = runCatching { ToneGenerator(AudioManager.STREAM_NOTIFICATION, 70) }.getOrNull()
        tts = AlfredTts(
            this,
            onSpeaking = { speaking -> mainHandler.post { onTtsSpeaking(speaking) } },
            onUtteranceDone = { id ->
                mainHandler.post {
                    if (id == pendingGreetingId) onGreetingDone()
                    if (replyIds.remove(id) && replyIds.isEmpty()) scheduleFollowUp()
                }
            },
        )

        scope.launch {
            container.settings.settings.collect {
                settings = it
                tts?.configure(it.ttsVoice, it.ttsRate, it.ttsPitch)
                tts?.configureCloud(it.cloudTts, it.serverUrl, it.authToken, it.cloudVoice)
                // Ascolto disattivato (dalle Impostazioni, dalla top bar o altrove): se il servizio sta solo
                // aspettando "Alfred" si spegne da solo, senza dipendere dall'app aperta.
                if (!it.alwaysListening && mode == Mode.WAKE && speechService != null) {
                    Log.i(TAG, "Ascolto sempre attivo disattivato: arresto il servizio")
                    stopSelf()
                }
            }
        }
        scope.launch {
            container.repository.voiceReplies.collect { reply ->
                fillerJob?.cancel()
                if (settings.ttsEnabled) {
                    followUpJob?.cancel()
                    tts?.speak(reply)?.let { replyIds += it }
                }
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val action = intent?.action
        if (action == ACTION_STOP) {
            scope.launch { container.settings.setAlwaysListening(false) }
            stopSelf()
            return START_NOT_STICKY
        }
        if (action == ACTION_TEST_STOP) {
            if (mode == Mode.TEST) endTest() else if (models == null) stopSelf()
            return START_NOT_STICKY
        }
        if (action == ACTION_ENROLL_CANCEL) {
            if (mode == Mode.ENROLL) endEnrollment(saved = false) else if (models == null) stopSelf()
            return START_NOT_STICKY
        }

        if (!ListenerController.hasMicPermission(this) || !goForeground()) {
            stopSelf()
            return START_NOT_STICKY
        }

        if (models == null) {
            pendingAction = action
            loadModelsAndStart()
        } else {
            dispatch(action)
        }
        return START_STICKY
    }

    private fun dispatch(action: String?) {
        when (action) {
            ACTION_PTT -> startCommand()
            ACTION_ENROLL -> startEnrollment()
            ACTION_TEST -> startTest()
            else -> if (speechService == null) startWake()
        }
    }

    private fun goForeground(): Boolean = try {
        val type = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R)
            ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE else 0
        ServiceCompat.startForeground(
            this, Notifications.LISTEN_ID,
            Notifications.listening(this, "Avvio in corso…"), type,
        )
        true
    } catch (e: Exception) {
        // Android 14+: un FGS microfono non può partire dal background (es. riavvio sticky).
        Log.w(TAG, "Impossibile avviare il foreground service", e)
        false
    }

    private fun loadModelsAndStart() {
        publish(ListenState.LOADING, "Caricamento modelli vocali…")
        scope.launch {
            try {
                settings = container.settings.settings.first()
                models = VoskModelHolder.get(applicationContext) { msg ->
                    mainHandler.post { publish(ListenState.LOADING, msg) }   // primo avvio: download dal server
                }
                val action = pendingAction
                pendingAction = null
                dispatch(action)
            } catch (e: Exception) {
                Log.e(TAG, "Modelli Vosk non disponibili", e)
                publish(ListenState.ERROR, e.message?.takeIf { it.startsWith("Modelli") }
                    ?: "Modelli vocali mancanti: controlla la connessione al server e riprova")
                ListenerStateBus.setEnroll(null)
            }
        }
    }

    // ---------------- Modalità ----------------

    private fun newWakeRecognizer(m: VoskModels): Recognizer =
        Recognizer(m.wake, SAMPLE_RATE, WAKE_GRAMMAR).apply {
            setWords(true)
            m.speaker?.let { setSpeakerModel(it) }
        }

    private fun startWake() {
        val m = models ?: return
        commandTimeout?.cancel()
        mode = Mode.WAKE
        try {
            startRecognition(newWakeRecognizer(m))
            publish(
                ListenState.WAKE,
                if (m.wakeIsEnglish) "In ascolto: di' \"Alfred\""
                else "Attenzione: manca model-en, \"Alfred\" potrebbe non essere riconosciuto",
            )
        } catch (e: Exception) {
            fail(e)
        }
    }

    /**
     * Passa all'ascolto del comando.
     * Con `greet`: Alfred dice "Ciao <nome>, come posso aiutarti?" e il microfono si apre solo quando
     * ha finito di parlare (così non registra la propria voce). Senza saluto: beep e via.
     */
    private fun startCommand(greet: Boolean = false, isFollowUp: Boolean = false) {
        models ?: return
        bargeActive = false          // il microfono del barge-in lascia il posto a quello del comando
        bargeEnd?.cancel()
        mode = Mode.COMMAND
        followUp = isFollowUp
        heardSpeech = false
        followUpJob?.cancel()
        commandListening = false
        commandTimeout?.cancel()
        ListenerStateBus.setPartial("")
        stopRecognition()
        publish(ListenState.COMMAND, if (isFollowUp) "Continui pure…" else "Ti ascolto…")

        val greetingText = AlfredTts.greeting(settings.userName, settings.addressAs)
        val id = if (greet && settings.greetingEnabled) tts?.speak(greetingText, flush = true) else null
        if (id != null) {
            pendingGreetingId = id
            // se il TTS non notifica la fine (motore bloccato), apri comunque il microfono
            greetingFallback?.cancel()
            greetingFallback = scope.launch {
                delay(GREETING_MAX_MS)
                if (pendingGreetingId == id) onGreetingDone()
            }
        } else {
            beep(if (isFollowUp) ToneGenerator.TONE_PROP_BEEP else ToneGenerator.TONE_PROP_ACK)
            mainHandler.postDelayed({ beginCommandRecognition() }, 180) // per non registrare il beep
        }
    }

    /**
     * Conversazione continua: finita di leggere l'ultima risposta, se Alfred stava aspettando "Alfred",
     * apre il microfono per il seguito. Una breve attesa: se arriva un'altra risposta (più esperti), aspetta anche quella.
     */
    private fun scheduleFollowUp() {
        followUpJob?.cancel()
        if (!settings.followUp || !settings.alwaysListening) return
        followUpJob = scope.launch {
            delay(FOLLOW_UP_GRACE_MS)
            if (mode == Mode.WAKE && replyIds.isEmpty() && models != null) startCommand(greet = false, isFollowUp = true)
        }
    }

    private fun onGreetingDone() {
        pendingGreetingId = null
        greetingFallback?.cancel()
        // breve pausa: l'altoparlante si spegne del tutto prima di aprire il microfono
        mainHandler.postDelayed({ beginCommandRecognition() }, 150)
    }

    private fun beginCommandRecognition() {
        val m = models ?: return
        if (mode != Mode.COMMAND || commandListening) return
        try {
            val rec = Recognizer(m.command, SAMPLE_RATE).apply { m.speaker?.let { setSpeakerModel(it) } }
            startRecognition(rec, capture = settings.cloudStt)
            commandListening = true
            publish(ListenState.COMMAND, if (followUp) "Continui pure…" else "Ti ascolto…")
            // il tempo per parlare parte da qui, non dall'inizio del saluto; nel seguito è più corto:
            // se non dici nulla, torna ad aspettare "Alfred"
            armCommandTimeout(if (followUp) FOLLOW_UP_TIMEOUT_MS else COMMAND_TIMEOUT_MS)
        } catch (e: Exception) {
            fail(e)
        }
    }

    private fun armCommandTimeout(ms: Long) {
        commandTimeout?.cancel()
        commandTimeout = scope.launch {
            delay(ms)
            if (mode == Mode.COMMAND) finishCommand(null)
        }
    }

    private fun finishCommand(text: String?) {
        commandTimeout?.cancel()
        val wasFollowUp = followUp
        followUp = false
        pendingGreetingId = null
        greetingFallback?.cancel()
        commandListening = false
        ListenerStateBus.setPartial("")
        if (!text.isNullOrBlank() && wasFollowUp && CLOSING.matches(text.lowercase().trim())) {
            // "grazie", "basta così": la conversazione è finita, si torna ad aspettare "Alfred"
            tts?.speak(AlfredTts.goodbye(settings.addressAs), flush = true)
            resumeOrStop()
            return
        }
        if (!text.isNullOrBlank() && wasFollowUp && text.lowercase().trim() == WAKE_WORD) {
            startCommand(greet = true)          // ha richiamato "Alfred" nel seguito: saluto e ascolto
            return
        }
        if (!text.isNullOrBlank()) {
            // App bloccata con PIN: la voce non deve aggirare il blocco. Si accettano comandi solo
            // se la verifica della tua voce è attiva (altrimenti chiunque potrebbe parlare ad Alfred).
            if (container.appLock.isLocked && !settings.verifyActive) {
                tts?.speak(if (settings.addressAs == "nome") "Per sicurezza sblocca prima l'app, oppure attiva il riconoscimento della tua voce."
                    else "Per sicurezza, ${settings.addressAs}, sblocchi prima l'app oppure attivi il riconoscimento della sua voce.", flush = true)
                Notifications.update(this, "Comando ignorato: app bloccata")
            } else {
                container.repository.sendChat(text, source = "voice")
                startFiller()
            }
        }
        resumeOrStop()
    }

    /** Se la risposta non arriva entro [FILLER_MS], Alfred dice "Un momento, signore": sa che hai parlato. */
    private fun startFiller() {
        fillerJob?.cancel()
        if (!settings.ttsEnabled) return
        fillerJob = scope.launch {
            delay(FILLER_MS)
            tts?.speak(AlfredTts.filler(settings.addressAs, fillerCount++))
        }
    }

    private fun resumeOrStop() {
        if (settings.alwaysListening) startWake() else stopSelf()
    }

    // ---------------- Registrazione impronta vocale ----------------
    //
    // Fase 1 (PHRASES): leggi ENROLL_PHRASES frasi lunghe (≥2,5 s di voce ciascuna) col modello
    //   italiano a vocabolario completo → impronta principale, indipendente dal testo.
    // Fase 2 (WAKE_WORD): ripeti "Alfred" ENROLL_WAKE volte col recognizer della wake word
    //   → impronta corta per il primo filtro sull'attivazione.

    private fun progress(message: String, finished: Boolean = false) = EnrollProgress(
        done = phraseSamples.size + verifySamples.size + wakeSamples.size,
        total = ENROLL_PHRASES + ENROLL_VERIFY + ENROLL_WAKE,
        message = message,
        finished = finished,
        stage = enrollStage,
        phrase = when {
            finished -> null
            enrollStage == EnrollStage.PHRASES -> ENROLL_TEXTS[phraseSamples.size % ENROLL_TEXTS.size]
            enrollStage == EnrollStage.VERIFY -> VERIFY_TEXTS[verifySamples.size % VERIFY_TEXTS.size]
            else -> null
        },
        phraseSeconds = (phraseBuffer?.frames ?: 0) / 100f,
    )

    private fun startEnrollment() {
        val m = models ?: return
        if (m.speaker == null) {
            ListenerStateBus.setEnroll(
                EnrollProgress(0, ENROLL_PHRASES + ENROLL_VERIFY + ENROLL_WAKE,
                    "Manca il modello del parlante (model-spk): vedi README", finished = true)
            )
            resumeOrStop()
            return
        }
        commandTimeout?.cancel()
        mode = Mode.ENROLL
        enrollStage = EnrollStage.PHRASES
        phraseSamples.clear()
        wakeSamples.clear()
        verifySamples.clear()
        phraseBuffer = null
        phraseWords = 0
        try {
            startEnrollRecognizer(
                Recognizer(m.command, SAMPLE_RATE).apply { setSpeakerModel(m.speaker) }
            )
            publish(ListenState.ENROLLING, "Registrazione voce: leggi le frasi")
            ListenerStateBus.setEnroll(progress("Leggi ad alta voce, senza fermarti:"))
            enrollTimeout?.cancel()
            enrollTimeout = scope.launch {
                delay(ENROLL_TIMEOUT_MS)
                if (mode == Mode.ENROLL) endEnrollment(saved = false, message = "Tempo scaduto, riprova")
            }
        } catch (e: Exception) {
            fail(e)
        }
    }

    /** Avvia un recognizer di registrazione ignorando i risultati "stale" del precedente. */
    private fun startEnrollRecognizer(rec: Recognizer) {
        startRecognition(rec)
        enrollAcceptFrom = SystemClock.elapsedRealtime() + STALE_RESULT_MS
    }

    private fun onEnrollResult(json: JSONObject) {
        if (SystemClock.elapsedRealtime() < enrollAcceptFrom) return
        val text = json.optString("text").replace("[unk]", "").trim()
        if (text.isEmpty()) return
        val emb = SpeakerVerifier.extract(json)
        when (enrollStage) {
            EnrollStage.PHRASES -> onEnrollPhrase(text, emb)
            EnrollStage.VERIFY -> onEnrollVerify(emb)
            EnrollStage.WAKE_WORD -> onEnrollWake(json, emb)
        }
    }

    private fun onEnrollPhrase(text: String, emb: SpeakerVerifier.Embedding?) {
        if (emb == null || emb.frames <= 0) return
        // Vosk chiude il risultato a ogni pausa: i segmenti della stessa frase si sommano
        phraseBuffer = SpeakerVerifier.merge(phraseBuffer, emb)
        phraseWords += text.split(' ').count { it.isNotBlank() }
        val buf = phraseBuffer!!
        if (buf.frames < SpeakerVerifier.MIN_PHRASE_FRAMES || phraseWords < 4) {
            ListenerStateBus.setEnroll(progress("Continua a leggere…"))
            return
        }
        phraseSamples += buf
        phraseBuffer = null
        phraseWords = 0
        beep(ToneGenerator.TONE_PROP_BEEP)
        if (phraseSamples.size < ENROLL_PHRASES) {
            ListenerStateBus.setEnroll(progress("Bene! Ora questa:"))
            return
        }
        // Fase 2: comandi brevi di verifica, con lo stesso recognizer (servono per tarare la soglia)
        enrollStage = EnrollStage.VERIFY
        enrollAcceptFrom = SystemClock.elapsedRealtime() + STALE_RESULT_MS
        ListenerStateBus.setEnroll(progress("Ora 3 comandi brevi, come li diresti ad Alfred:"))
    }

    private fun onEnrollVerify(emb: SpeakerVerifier.Embedding?) {
        if (emb == null || emb.frames < SpeakerVerifier.MIN_COMMAND_FRAMES) {
            ListenerStateBus.setEnroll(progress("Un po' più lentamente, frase intera:"))
            return
        }
        verifySamples += emb
        beep(ToneGenerator.TONE_PROP_BEEP)
        if (verifySamples.size < ENROLL_VERIFY) {
            ListenerStateBus.setEnroll(progress("Bene! Ancora:"))
            return
        }
        // Fase 3: "Alfred"
        val m = models ?: return
        enrollStage = EnrollStage.WAKE_WORD
        try {
            startEnrollRecognizer(newWakeRecognizer(m))
            ListenerStateBus.setEnroll(progress("Ultimo passo: di' \"Alfred\" da solo, con una pausa ogni volta"))
        } catch (e: Exception) {
            fail(e)
        }
    }

    private fun onEnrollWake(json: JSONObject, emb: SpeakerVerifier.Embedding?) {
        val word = json.optJSONArray("result")?.singleWordOrNull()
        val ok = word != null && word.optString("word") == WAKE_WORD &&
            word.optDouble("conf", 0.0) >= ENROLL_MIN_CONF &&
            emb != null && emb.frames >= SpeakerVerifier.MIN_FRAMES
        if (!ok || emb == null) {
            ListenerStateBus.setEnroll(progress("Non ho capito bene: ripeti solo \"Alfred\""))
            return
        }
        wakeSamples += emb
        beep(ToneGenerator.TONE_PROP_BEEP)
        if (wakeSamples.size >= ENROLL_WAKE) {
            endEnrollment(saved = true)
        } else {
            ListenerStateBus.setEnroll(progress("Bene! Ancora ${ENROLL_WAKE - wakeSamples.size}…"))
        }
    }

    private fun endEnrollment(saved: Boolean, message: String? = null) {
        enrollTimeout?.cancel()
        stopRecognition()
        if (saved) {
            val cal = SpeakerVerifier.buildProfile(phraseSamples.toList(), verifySamples.toList(), wakeSamples.toList())
            val profile = cal.profile
            scope.launch { container.settings.saveVoiceProfile(profile) }
            val qualityMsg = when (profile.quality) {
                "good" -> "Registrazione buona."
                "fair" -> "Registrazione discreta: se ti respinge spesso, rifalla in un ambiente più silenzioso."
                "poor" -> "Registrazione rumorosa: ti consiglio di rifarla in silenzio, a 30-50 cm dal telefono."
                else -> ""
            }
            ListenerStateBus.setEnroll(
                progress(
                    "Voce registrata ✓ $qualityMsg\n${"%.0f".format(profile.phraseSeconds)} s di voce · " +
                        "soglie: comandi ${"%.2f".format(profile.phraseThreshold)}, " +
                        "\"Alfred\" ${"%.2f".format(profile.calibratedThreshold)}\n" +
                        "Ora usa \"Prova il riconoscimento\" per verificarla.",
                    finished = true,
                )
            )
        } else {
            ListenerStateBus.setEnroll(message?.let { progress(it, finished = true) })
        }
        phraseSamples.clear()
        wakeSamples.clear()
        verifySamples.clear()
        phraseBuffer = null
        phraseWords = 0
        mode = Mode.WAKE
        resumeOrStop()
    }

    // ---------------- Prova del riconoscimento (non esegue comandi) ----------------

    private fun startTest() {
        val m = models ?: return
        if (m.speaker == null || settings.voiceProfile == null) {
            ListenerStateBus.setCheck(VoiceCheck(0f, null, accepted = false,
                reason = if (m.speaker == null) "modello del parlante mancante" else "registra prima la tua voce"))
            resumeOrStop()
            return
        }
        commandTimeout?.cancel()
        mode = Mode.TEST
        try {
            startRecognition(Recognizer(m.command, SAMPLE_RATE).apply { setSpeakerModel(m.speaker) })
            enrollAcceptFrom = SystemClock.elapsedRealtime() + STALE_RESULT_MS
            publish(ListenState.TESTING, "Prova: parla normalmente")
            testTimeout?.cancel()
            testTimeout = scope.launch { delay(TEST_TIMEOUT_MS); if (mode == Mode.TEST) endTest() }
        } catch (e: Exception) {
            fail(e)
        }
    }

    private fun onTestResult(json: JSONObject) {
        if (SystemClock.elapsedRealtime() < enrollAcceptFrom) return
        val text = json.optString("text").replace("[unk]", "").trim()
        if (text.isEmpty()) return
        val profile = settings.voiceProfile ?: return
        val emb = SpeakerVerifier.extract(json)
        val check = when {
            emb == null -> VoiceCheck(0f, null, false, "nessuna impronta: controlla model-spk")
            emb.frames < SpeakerVerifier.MIN_COMMAND_FRAMES ->
                VoiceCheck(1f, SpeakerVerifier.scoreCommand(emb, profile), false, "frase troppo breve: parla per almeno 1 secondo")
            else -> {
                val score = SpeakerVerifier.scoreCommand(emb, profile)
                val ok = score >= settings.commandSpeakerThreshold
                VoiceCheck(1f, score, ok, if (ok) "prova: riconosciuto" else "prova: voce non riconosciuta")
            }
        }
        ListenerStateBus.setCheck(check)
    }

    private fun endTest() {
        testTimeout?.cancel()
        stopRecognition()
        mode = Mode.WAKE
        resumeOrStop()
    }

    // ---------------- Riconoscimento ----------------

    private fun startRecognition(rec: Recognizer, capture: Boolean = false) {
        stopRecognition()
        recognizer = rec
        if (capture) {
            // comando: Vosk legge dal nostro microfono, che conserva l'audio per la trascrizione sul server
            val tee = runCatching { TeeMicStream() }.getOrNull()
            if (tee != null) {
                micTee = tee
                streamService = SpeechStreamService(rec, tee, SAMPLE_RATE).also { it.start(this) }
                return
            }
        }
        speechService = SpeechService(rec, SAMPLE_RATE).also { it.startListening(this) }
    }

    private fun stopRecognition() {
        streamService?.stop()
        streamService = null
        micTee?.close()
        micTee = null
        speechService?.let {
            it.stop()
            it.shutdown()
        }
        speechService = null
        recognizer?.close()
        recognizer = null
    }

    private fun onTtsSpeaking(speaking: Boolean) {
        if (speaking) {
            bargeEnd?.cancel()
            if (bargeActive) return                       // frase successiva della stessa risposta
            if (mode == Mode.WAKE && settings.bargeIn && models != null && startBargeIn()) return
            speechService?.setPause(true)
            publish(ListenState.SPEAKING, "Alfred sta parlando…")
            return
        }
        if (bargeActive) {
            // la voce di Android segnala la fine a ogni frase: si aspetta un attimo prima di chiudere il barge-in
            bargeEnd?.cancel()
            bargeEnd = scope.launch {
                delay(BARGE_END_MS)
                if (bargeActive) {
                    bargeActive = false
                    startWake()
                }
            }
            return
        }
        speechService?.setPause(false)
        if (mode == Mode.WAKE && speechService != null) {
            publish(ListenState.WAKE, "In ascolto: di' \"Alfred\"")
        }
    }

    /** Microfono con cancellazione dell'eco + riconoscitore che conosce solo poche parole. */
    private fun startBargeIn(): Boolean {
        val m = models ?: return false
        return try {
            stopRecognition()
            val stream = TeeMicStream(maxBytes = 0, echoCancel = true)
            val rec = Recognizer(m.wake, SAMPLE_RATE, if (m.wakeIsEnglish) BARGE_GRAMMAR_EN else BARGE_GRAMMAR_IT)
                .apply {
                    setWords(true)
                    m.speaker?.let { setSpeakerModel(it) }
                }
            recognizer = rec
            micTee = stream
            streamService = SpeechStreamService(rec, stream, SAMPLE_RATE).also { it.start(this) }
            bargeActive = true
            publish(ListenState.SPEAKING, "Alfred sta parlando… (di' \"Alfred\" o \"stop\" per interromperlo)")
            true
        } catch (e: Exception) {
            Log.w(TAG, "Barge-in non disponibile: microfono in pausa", e)
            stopRecognition()
            bargeActive = false
            runCatching { startWake() }
            speechService?.setPause(true)
            false
        }
    }

    /**
     * Interruzione: una sola parola tra quelle ammesse, chiara, con la tua voce se la verifica è attiva (la voce di
     * Alfred dall'altoparlante non deve fermarlo da sola). Ritorna la parola, o null.
     */
    private fun checkBarge(json: JSONObject): String? {
        val word = json.optJSONArray("result")?.singleWordOrNull() ?: return null
        val w = word.optString("word")
        if (w !in BARGE_WORDS) return null
        val conf = word.optDouble("conf", 0.0).toFloat()
        if (conf < settings.wakeThreshold) return null
        val profile = settings.voiceProfile
        if (settings.verifyActive && profile != null) {
            val emb = SpeakerVerifier.extract(json) ?: return null
            if (emb.frames < SpeakerVerifier.MIN_FRAMES) return null
            val score = SpeakerVerifier.scoreWake(emb, profile)
            ListenerStateBus.setCheck(VoiceCheck(conf, score, accepted = score >= settings.speakerThreshold,
                reason = if (score >= settings.speakerThreshold) "interrotto" else "voce diversa dalla tua"))
            if (score < settings.speakerThreshold) return null
        }
        return w
    }

    private fun onBarge(word: String) {
        Log.i(TAG, "Barge-in: «$word»")
        bargeActive = false
        bargeEnd?.cancel()
        fillerJob?.cancel()
        followUpJob?.cancel()
        replyIds.clear()
        tts?.stop()
        stopRecognition()
        if (word == WAKE_WORD) startCommand(greet = false) else startWake()
    }

    // ---------------- RecognitionListener (callback sul main thread) ----------------

    override fun onPartialResult(hypothesis: String?) {
        if (mode != Mode.COMMAND || !commandListening || hypothesis == null) return
        val partial = runCatching { JSONObject(hypothesis).optString("partial") }.getOrDefault("")
        ListenerStateBus.setPartial(partial)
        if (!heardSpeech && partial.isNotBlank()) {   // sta parlando: più tempo per finire la frase
            heardSpeech = true
            armCommandTimeout(COMMAND_SPEECH_MS)
        }
    }

    override fun onResult(hypothesis: String?) = handleResult(hypothesis)

    override fun onFinalResult(hypothesis: String?) = handleResult(hypothesis)

    private fun handleResult(hypothesis: String?) {
        if (hypothesis == null) return
        val json = runCatching { JSONObject(hypothesis) }.getOrNull() ?: return
        if (bargeActive) {
            checkBarge(json)?.let { onBarge(it) }
            return
        }
        when (mode) {
            Mode.WAKE -> if (checkWake(json)) startCommand(greet = true)
            Mode.ENROLL -> onEnrollResult(json)
            Mode.TEST -> onTestResult(json)
            Mode.COMMAND -> {
                if (!commandListening) return // risultato finale del recognizer "wake" appena fermato
                val text = json.optString("text").replace("[unk]", "").trim()
                if (text.isEmpty()) return
                if (!checkCommandSpeaker(json)) {
                    beep(ToneGenerator.TONE_PROP_NACK)
                    Notifications.update(this, "Voce non riconosciuta: comando ignorato")
                    finishCommand(null)
                } else {
                    val pcm = micTee?.pcm()
                    if (settings.cloudStt && pcm != null && pcm.size >= MIN_CLOUD_AUDIO) {
                        // trascrizione precisa sul server; se non arriva in tempo resta quella di Vosk
                        commandListening = false
                        commandTimeout?.cancel()
                        stopRecognition()
                        publish(ListenState.COMMAND, "Ho capito, un attimo…")
                        scope.launch {
                            val cloud = withTimeoutOrNull(CLOUD_STT_MS) { CloudStt.transcribe(settings, pcm) }
                            Log.i(TAG, "Comando: Vosk «$text» · server «${cloud ?: "-"}»")
                            if (mode == Mode.COMMAND) finishCommand(cloud?.takeIf { it.isNotBlank() } ?: text)
                        }
                    } else {
                        finishCommand(text)
                    }
                }
            }
        }
    }

    /**
     * Regole rigide della wake word:
     *  1. l'enunciato contiene UNA sola parola ed è "alfred" (niente [unk] prima o dopo:
     *     "Alfredo", "alfred è uscito", parole simili dentro frasi → scartati);
     *  2. confidenza della parola >= soglia;
     *  3. durata tra 0,25 e 1,2 s;
     *  4. se la verifica è attiva: x-vector abbastanza lungo e simile all'impronta.
     */
    private fun checkWake(json: JSONObject): Boolean {
        val text = json.optString("text").trim()
        if (text.isEmpty()) return false
        val word = json.optJSONArray("result")?.singleWordOrNull()

        fun reject(reason: String, conf: Float = 0f, spk: Float? = null): Boolean {
            ListenerStateBus.setCheck(VoiceCheck(conf, spk, accepted = false, reason = reason))
            return false
        }

        if (word == null || word.optString("word") != WAKE_WORD) return reject("non era solo \"Alfred\"")
        val conf = word.optDouble("conf", 0.0).toFloat()
        if (conf < settings.wakeThreshold) return reject("parola poco chiara", conf)
        val duration = word.optDouble("end", 0.0) - word.optDouble("start", 0.0)
        if (duration !in 0.25..1.2) return reject("durata anomala", conf)

        var spkScore: Float? = null
        val profile = settings.voiceProfile
        if (settings.verifyActive && profile != null) {
            val emb = SpeakerVerifier.extract(json)
            if (emb == null) return reject("impossibile verificare la voce (model-spk?)", conf)
            if (emb.frames < SpeakerVerifier.MIN_FRAMES) return reject("voce troppo breve", conf)
            spkScore = SpeakerVerifier.scoreWake(emb, profile)
            if (spkScore < settings.speakerThreshold) return reject("voce diversa dalla tua", conf, spkScore)
        }
        ListenerStateBus.setCheck(VoiceCheck(conf, spkScore, accepted = true, reason = "attivato"))
        return true
    }

    /**
     * Sul comando (più lungo, x-vector più affidabile) ricontrolla la voce con l'impronta
     * delle FRASI. È il controllo principale: "Alfred" è solo il primo filtro.
     */
    private fun checkCommandSpeaker(json: JSONObject): Boolean {
        val profile = settings.voiceProfile
        if (!settings.verifyActive || profile == null) return true
        // Verifica attiva ma niente x-vector (es. model-spk rimosso): nel dubbio si respinge
        val emb = SpeakerVerifier.extract(json) ?: run {
            ListenerStateBus.setCheck(VoiceCheck(1f, null, accepted = false, reason = "impossibile verificare la voce"))
            return false
        }
        // comando cortissimo (< 1 s): vale la verifica già fatta su "Alfred"
        if (emb.frames < SpeakerVerifier.MIN_COMMAND_FRAMES) return true
        val score = SpeakerVerifier.scoreCommand(emb, profile)
        val ok = score >= settings.commandSpeakerThreshold
        ListenerStateBus.setCheck(
            VoiceCheck(1f, score, accepted = ok, reason = if (ok) "comando accettato" else "comando da un'altra voce")
        )
        // comando sicuramente tuo (sopra la soglia con margine, abbastanza lungo): l'impronta impara le
        // condizioni reali (distanza, rumore di casa, tono) che in registrazione non c'erano
        if (ok && score >= settings.commandSpeakerThreshold + SpeakerVerifier.ADAPT_MARGIN &&
            emb.frames >= SpeakerVerifier.ADAPT_MIN_FRAMES) {
            scope.launch { container.settings.updateVoiceProfile(SpeakerVerifier.adapt(profile, emb)) }
        }
        return ok
    }

    override fun onError(exception: Exception?) {
        Log.w(TAG, "Errore riconoscimento", exception)
        stopRecognition()
        publish(ListenState.ERROR, "Errore microfono, riprovo…")
        scope.launch {
            delay(2_000)
            when (mode) {
                Mode.ENROLL -> endEnrollment(saved = false, message = "Errore microfono, riprova")
                Mode.TEST -> endTest()
                else -> startWake()
            }
        }
    }

    override fun onTimeout() {
        when (mode) {
            Mode.COMMAND -> finishCommand(null)
            Mode.ENROLL -> endEnrollment(saved = false, message = "Tempo scaduto, riprova")
            Mode.TEST -> endTest()
            Mode.WAKE -> startWake()
        }
    }

    // ---------------- Utility ----------------

    /** Restituisce la parola se l'enunciato è composto da esattamente una parola. */
    private fun JSONArray.singleWordOrNull(): JSONObject? =
        if (length() == 1) optJSONObject(0) else null

    private fun publish(state: ListenState, text: String) {
        ListenerStateBus.set(state)
        Notifications.update(this, text)
    }

    private fun fail(e: Exception) {
        Log.e(TAG, "Recognizer error", e)
        publish(ListenState.ERROR, "Errore riconoscimento vocale")
    }

    private fun beep(toneType: Int) {
        tone?.startTone(toneType, 120)
    }

    override fun onDestroy() {
        bargeEnd?.cancel()
        commandTimeout?.cancel()
        followUpJob?.cancel()
        enrollTimeout?.cancel()
        testTimeout?.cancel()
        greetingFallback?.cancel()
        stopRecognition()
        tts?.shutdown()
        tone?.release()
        scope.cancel()
        ListenerStateBus.set(ListenState.OFF)
        ListenerStateBus.setPartial("")
        super.onDestroy()
    }

    companion object {
        private const val TAG = "AlfredListener"
        const val ACTION_START = "com.alfred.app.action.START"
        const val ACTION_PTT = "com.alfred.app.action.PTT"
        const val ACTION_STOP = "com.alfred.app.action.STOP"
        const val ACTION_ENROLL = "com.alfred.app.action.ENROLL"
        const val ACTION_ENROLL_CANCEL = "com.alfred.app.action.ENROLL_CANCEL"
        const val ACTION_TEST = "com.alfred.app.action.VOICE_TEST"
        const val ACTION_TEST_STOP = "com.alfred.app.action.VOICE_TEST_STOP"
        private const val TEST_TIMEOUT_MS = 60_000L
        private const val GREETING_MAX_MS = 6_000L

        private const val SAMPLE_RATE = 16_000f
        private const val COMMAND_TIMEOUT_MS = 8_000L
        /** Seguito della conversazione: secondi per cominciare a parlare, poi torna ad aspettare "Alfred". */
        private const val FOLLOW_UP_TIMEOUT_MS = 6_000L
        private const val FILLER_MS = 1_800L
        private const val CLOUD_STT_MS = 4_500L
        private const val MIN_CLOUD_AUDIO = 16_000          // mezzo secondo di audio
        private const val FOLLOW_UP_GRACE_MS = 400L
        /** Quando hai cominciato a parlare: tempo massimo per finire la frase. */
        private const val COMMAND_SPEECH_MS = 15_000L
        /** Frasi che chiudono la conversazione nel seguito (non vengono mandate ad Alfred). */
        private val CLOSING = Regex(
            "^(?:ok(?:ay)?[ ,]*)?(?:grazie(?: mille| tante| alfred)?|basta(?: così)?|niente(?: altro)?|nient'?altro|" +
                "a posto(?: così)?|è tutto|tutto qui|va bene(?: grazie| così)?|no grazie|stop|fine|perfetto(?: grazie)?)[.!]*$"
        )
        private const val ENROLL_TIMEOUT_MS = 180_000L
        private const val STALE_RESULT_MS = 300L
        const val ENROLL_PHRASES = 5
        const val ENROLL_WAKE = 5
        const val ENROLL_VERIFY = 3
        private const val ENROLL_MIN_CONF = 0.6

        /** Frasi foneticamente varie (~4-5 s ciascuna), lette in registrazione. */
        val ENROLL_TEXTS = listOf(
            "Buongiorno Alfred, oggi vorrei sapere cosa prevede il mio piano di allenamento.",
            "Ricordami di bere più acqua durante la giornata e di fare una pausa ogni ora.",
            "Quali sono i ristoranti migliori in zona per una cena tranquilla sabato sera?",
            "Il mio obiettivo è perdere qualche chilo senza rinunciare alla pasta e al buon vino.",
            "Prenota un tavolo per due persone alle otto e mezza e mandami subito la conferma.",
        )

        /** Comandi brevi (1-2 s) come quelli reali: servono a tarare la soglia dei comandi. */
        val VERIFY_TEXTS = listOf(
            "Che allenamento ho oggi?",
            "Quante calorie ho mangiato?",
            "Trovami un ristorante per stasera.",
        )

        /** Solo "alfred": niente varianti. [unk] assorbe tutto il resto. */
        private const val WAKE_WORD = "alfred"
        private const val WAKE_GRAMMAR = """["alfred", "[unk]"]"""
        /** Barge-in: il modello inglese della parola d'attivazione conosce «alfred» e «stop» (non «basta»). */
        private const val BARGE_GRAMMAR_EN = """["alfred", "stop", "[unk]"]"""
        private const val BARGE_GRAMMAR_IT = """["alfred", "stop", "basta", "zitto", "[unk]"]"""
        private val BARGE_WORDS = setOf("alfred", "stop", "basta", "zitto")
        private const val BARGE_END_MS = 600L
    }
}

package com.alfred.app.data

import android.content.Context
import com.alfred.app.BuildConfig
import com.alfred.app.net.AckPayload
import com.alfred.app.net.AlfredSocket
import com.alfred.app.net.ChatPayload
import com.alfred.app.net.ConciergeCard
import com.alfred.app.net.ConciergeCards
import com.alfred.app.net.ConciergeRequest
import com.alfred.app.net.ConnectionState
import com.alfred.app.net.DeviceRegister
import com.alfred.app.net.Domain
import com.alfred.app.net.Envelope
import com.alfred.app.net.ErrorPayload
import com.alfred.app.net.DetectedLabel
import com.alfred.app.net.FoodAnalyze
import com.alfred.app.net.FoodItem
import com.alfred.app.net.FoodResult
import com.alfred.app.net.MsgType
import com.alfred.app.net.PlanConfirm
import com.alfred.app.net.PlanRequest
import com.alfred.app.net.TypingPayload
import com.alfred.app.net.WeekPlan
import com.alfred.app.net.decodePayload
import com.alfred.app.reminders.ReminderScheduler
import com.alfred.app.voice.Notifications
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.util.Collections
import java.util.UUID

enum class MsgStatus { PENDING, SENT, DELIVERED, ERROR }

data class ChatMessage(
    val id: String,
    val text: String,
    val fromMe: Boolean,
    val ts: Long,
    /** Foto mandata da me (solo in questa sessione: il server tiene la descrizione, non la foto). */
    val image: ByteArray? = null,
    val status: MsgStatus = MsgStatus.SENT,
    val agent: String? = null,
    val source: String = "text",
    /** Proposta di Alfred ancora da rispondere (null = nessuna o già risposta). */
    val suggestion: com.alfred.app.net.Suggestion? = null,
    /** Pulsante con un link (es. «Naviga» verso il luogo dell'impegno). */
    val link: com.alfred.app.net.ChatLink? = null,
    /** Ricetta del cuoco mostrata come card (con ⭐ Salva). */
    val recipe: com.alfred.app.net.RecipeData? = null,
    /** Resoconto mensile appena pronto, come card che lo apre. */
    val report: com.alfred.app.net.MonthlyReport? = null,
    /** Giudizio dato a questa risposta: 1 = 👍, -1 = 👎, 0 = nessuno. Serve ad addestrare gli esperti. */
    val rating: Int = 0,
    /** Il server ha la traccia della risposta: solo allora 👍/👎 servono (e si mostrano). */
    val rateable: Boolean = false,
    /** Ricerca approfondita appena finita, come card che apre il rapporto. */
    val research: com.alfred.app.net.ResearchItem? = null,
    /** Piano di business appena salvato, come card (Apri · PDF). */
    val business: com.alfred.app.net.BusinessPlan? = null,
)

/** Stato dell'analisi della foto del cibo (una alla volta). */
sealed interface FoodAnalysis {
    data object Idle : FoodAnalysis
    data class Analyzing(val requestId: String) : FoodAnalysis
    data class Done(val result: FoodResult) : FoodAnalysis
    data class Failed(val message: String) : FoodAnalysis
}

/** Stato del flusso di prenotazione del concierge. */
sealed interface BookingFlow {
    data class Requesting(val cardTitle: String) : BookingFlow
    data class Proposed(val proposal: com.alfred.app.net.BookingProposal) : BookingFlow
    data class Executing(val proposal: com.alfred.app.net.BookingProposal) : BookingFlow
    data class Done(val result: com.alfred.app.net.BookingResultPayload) : BookingFlow
    data class Failed(val message: String) : BookingFlow
}

/** Azione proposta da Agenda/Comunicazioni: si esegue solo dopo il tocco su "Conferma". */
sealed interface ActionFlow {
    data class Proposed(val proposal: com.alfred.app.net.ActionProposal) : ActionFlow
    data class Executing(val proposal: com.alfred.app.net.ActionProposal) : ActionFlow
    data class Done(val result: com.alfred.app.net.ActionResult) : ActionFlow
    data class Failed(val message: String) : ActionFlow
}

/** Ricetta di un pasto: richiesta in corso, pronta o fallita. */
sealed interface RecipeState {
    data class Loading(val requestId: String, val title: String) : RecipeState
    data class Ready(val recipe: com.alfred.app.net.RecipeData) : RecipeState
    data class Failed(val title: String, val message: String) : RecipeState
}

/** Prodotto scansionato: ricerca in corso o pronto da confermare (trovato o no). */
sealed interface ProductState {
    data class Loading(val requestId: String, val barcode: String, val expiry: String?) : ProductState
    data class Ready(val product: com.alfred.app.net.ProductData, val expiry: String?) : ProductState
}

/** Spiegazione di un esercizio: richiesta in corso, pronta o fallita. */
sealed interface ExerciseState {
    data class Loading(val requestId: String, val title: String) : ExerciseState
    data class Ready(val exercise: com.alfred.app.net.ExerciseData) : ExerciseState
    data class Failed(val title: String, val message: String) : ExerciseState
}

/** Un programma proposto dall'agent appena arrivato (per dialog/notifica). */
data class PlanProposalEvent(val plan: WeekPlan, val fromPush: Boolean)

/** Stato applicativo condiviso tra UI, servizio vocale, FCM e promemoria. */
private const val FOOD_TIMEOUT_MS = 60_000L

class AlfredRepository(
    context: Context,
    private val socket: AlfredSocket,
    private val scope: CoroutineScope,
    private val planStore: PlanStore,
    private val scheduler: ReminderScheduler,
    private val settingsRepo: SettingsRepository,
) {
    private val appContext = context.applicationContext
    val connection: StateFlow<ConnectionState> = socket.state

    // ---------- Chat ----------
    private val _messages = MutableStateFlow<List<ChatMessage>>(emptyList())
    val messages: StateFlow<List<ChatMessage>> = _messages.asStateFlow()

    private val _typing = MutableStateFlow<String?>(null) // null = nessuno, altrimenti nome agent
    val typing: StateFlow<String?> = _typing.asStateFlow()

    // ---------- Piani ----------
    /** Piani ATTIVI (confermati) per dominio. */
    private val _plans = MutableStateFlow<Map<String, WeekPlan>>(emptyMap())
    val plans: StateFlow<Map<String, WeekPlan>> = _plans.asStateFlow()

    /** Piani PROPOSTI dagli agent, in attesa di conferma. */
    private val _proposals = MutableStateFlow<Map<String, WeekPlan>>(emptyMap())
    val proposals: StateFlow<Map<String, WeekPlan>> = _proposals.asStateFlow()

    private val _newProposals = MutableSharedFlow<PlanProposalEvent>(extraBufferCapacity = 8)
    val newProposals: SharedFlow<PlanProposalEvent> = _newProposals.asSharedFlow()

    // ---------- Concierge ----------
    private val _cards = MutableStateFlow<List<ConciergeCard>>(emptyList())
    val cards: StateFlow<List<ConciergeCard>> = _cards.asStateFlow()

    /** Ultima posizione del telefono (null = permesso negato o non disponibile). */
    private val _here = MutableStateFlow<com.alfred.app.location.Here?>(null)
    val here: StateFlow<com.alfred.app.location.Here?> = _here.asStateFlow()

    private val _conciergeCity = MutableStateFlow<String?>(null)
    val conciergeCity: StateFlow<String?> = _conciergeCity.asStateFlow()

    private val _booking = MutableStateFlow<BookingFlow?>(null)
    val booking: StateFlow<BookingFlow?> = _booking.asStateFlow()

    // ---------- Agenda / Comunicazioni / Google ----------
    private val _action = MutableStateFlow<ActionFlow?>(null)
    val action: StateFlow<ActionFlow?> = _action.asStateFlow()
    // card arrivate mentre un'altra era aperta: si mostrano una dopo l'altra («1 di 3»), invece di sovrascriversi
    private val actionQueue = ArrayDeque<com.alfred.app.net.ActionProposal>()
    private val _actionWaiting = MutableStateFlow(0)
    val actionWaiting: StateFlow<Int> = _actionWaiting.asStateFlow()

    private val _google = MutableStateFlow<com.alfred.app.net.GoogleStatus?>(null)
    val google: StateFlow<com.alfred.app.net.GoogleStatus?> = _google.asStateFlow()

    /** URL di consenso Google da aprire nel browser (la UI lo apre appena arriva). */
    private val _googleAuthUrls = MutableSharedFlow<String>(extraBufferCapacity = 2)
    val googleAuthUrls: SharedFlow<String> = _googleAuthUrls.asSharedFlow()

    // ---------- Ricette ----------
    private val _recipe = MutableStateFlow<RecipeState?>(null)
    val recipe: StateFlow<RecipeState?> = _recipe.asStateFlow()
    private val recipeCache = mutableMapOf<String, com.alfred.app.net.RecipeData>()

    private val _loading = MutableStateFlow<Set<String>>(emptySet())
    val loading: StateFlow<Set<String>> = _loading.asStateFlow()

    private val _errors = MutableSharedFlow<String>(extraBufferCapacity = 8)
    val errors: SharedFlow<String> = _errors.asSharedFlow()

    /** Risposte a messaggi partiti da comando vocale: il servizio le legge col TTS. */
    private val _voiceReplies = MutableSharedFlow<String>(extraBufferCapacity = 8)
    val voiceReplies: SharedFlow<String> = _voiceReplies.asSharedFlow()
    private val voiceIds = Collections.synchronizedSet(mutableSetOf<String>())

    // ---------- Foto del cibo ----------
    private val _food = MutableStateFlow<FoodAnalysis>(FoodAnalysis.Idle)
    val food: StateFlow<FoodAnalysis> = _food.asStateFlow()
    private var foodTimeout: Job? = null

    private var stored = StoredPlans()
    private val storeMutex = Mutex()
    private val ready = CompletableDeferred<Unit>()

    init {
        scope.launch {
            stored = planStore.load()
            publishPlans()
            ready.complete(Unit)
        }
        scope.launch { socket.incoming.collect(::handle) }
        scope.launch {
            socket.state.collect { if (it == ConnectionState.CONNECTED) syncOnConnect() }
        }
        // Orari del briefing: al server a ogni modifica (e a ogni connessione, in syncOnConnect)
        scope.launch {
            settingsRepo.settings
                .map { briefingConfig(it) }
                .distinctUntilChanged()
                .collect { socket.send(Envelope.of(MsgType.BRIEFING_CONFIG, it)) }
        }
        // Se cambiano le impostazioni dei promemoria, riprogramma
        scope.launch {
            settingsRepo.settings
                .map { Triple(it.remindersEnabled, it.reminderLeadMinutes, it.mealCheck) }
                .distinctUntilChanged()
                .collect { (enabled, lead, mealCheck) ->
                    ready.await()
                    scheduler.reschedule(stored.active.values, lead, enabled, mealCheck)
                }
        }
    }

    // ======================= Chat =======================

    /** Pulsanti sotto una proposta di Alfred: "sì" invia la richiesta già scritta all'agent. */
    fun answerSuggestion(messageId: String, accepted: Boolean) {
        val s = _messages.value.firstOrNull { it.id == messageId }?.suggestion ?: return
        _messages.update { list -> list.map { if (it.id == messageId) it.copy(suggestion = null) else it } }
        socket.send(Envelope.of(MsgType.PROACTIVE_FEEDBACK, com.alfred.app.net.ProactiveFeedback(s.id, accepted)))
        if (accepted) sendChat(s.accept)
        else s.decline?.let { sendChat(it) }
    }

    /** 👍/👎 su una risposta (di nuovo lo stesso = tolto). Il commento spiega cosa non andava. */
    fun rateMessage(messageId: String, rating: Int, comment: String? = null) {
        val current = _messages.value.firstOrNull { it.id == messageId } ?: return
        val value = if (current.rating == rating && comment.isNullOrBlank()) 0 else rating
        _messages.update { list -> list.map { if (it.id == messageId) it.copy(rating = value) else it } }
        pendingRatings[messageId] = value
        // se il socket si sta riconnettendo (es. app appena riaperta) il giudizio resta in coda e parte appena
        // torna la connessione: il pollice resta selezionato, la conferma del server arriva dopo
        socket.send(Envelope.of(MsgType.CHAT_FEEDBACK,
            com.alfred.app.net.ChatFeedback(messageId, value, comment?.trim()?.takeIf { it.isNotEmpty() })))
    }

    /** Giudizi inviati e non ancora confermati: la cronologia ripresa dal server non li deve sovrascrivere. */
    private val pendingRatings = java.util.concurrent.ConcurrentHashMap<String, Int>()

    fun sendChat(text: String, source: String = "text", image: ByteArray? = null): String {
        val clean = text.trim()
        val id = UUID.randomUUID().toString()
        if (clean.isEmpty() && image == null) return id
        if (source == "voice") voiceIds += id
        _messages.update {
            it + ChatMessage(id, clean, fromMe = true, ts = System.currentTimeMillis(), image = image,
                status = MsgStatus.PENDING, source = source)
        }
        val payload = ChatPayload(clean, image = image?.let { android.util.Base64.encodeToString(it, android.util.Base64.NO_WRAP) },
            mime = image?.let { "image/jpeg" }, source = source)
        val sent = socket.send(Envelope.of(MsgType.CHAT_MESSAGE, payload, id))
        if (sent) setStatus(id, MsgStatus.SENT)
        return id
    }

    // ======================= Piani =======================

    fun requestPlan(domain: String, regenerate: Boolean = false) {
        _loading.update { it + domain }
        socket.send(Envelope.of(MsgType.PLAN_REQUEST, PlanRequest(domain, regenerate)))
        // rete di sicurezza: un server che non risponde non lascia la schermata in caricamento per sempre
        scope.launch {
            delay(if (regenerate) 120_000 else 20_000)
            _loading.update { it - domain }
        }
    }

    /**
     * Arriva un piano (WebSocket o push FCM):
     *  - stesso id del piano attivo → aggiorna i contenuti, nessuna richiesta di conferma;
     *  - status "active" → già confermato altrove: diventa attivo;
     *  - già rifiutato o già in attesa → ignorato;
     *  - altrimenti → PROPOSTA da confermare (dialog in app / notifica se in background).
     */
    fun receivePlan(incoming: WeekPlan, fromPush: Boolean = false) {
        scope.launch {
            storeMutex.withLock {
                ready.await()
                val id = incoming.key()
                val plan = incoming.copy(id = id)
                val domain = plan.domain
                _loading.update { it - domain }
                val activeId = stored.active[domain]?.id
                when {
                    id == activeId -> {
                        stored = stored.copy(active = stored.active + (domain to plan.copy(status = "active")))
                        persistAndReschedule()
                    }
                    plan.status == "active" -> activateLocked(plan, sendConfirm = false)
                    id in stored.rejected -> Unit
                    stored.proposals[domain]?.id == id -> Unit
                    else -> {
                        stored = stored.copy(proposals = stored.proposals + (domain to plan))
                        planStore.save(stored)
                        publishPlans()
                        _newProposals.emit(PlanProposalEvent(plan, fromPush))
                    }
                }
            }
        }
    }

    /** L'utente preme "Avvia programma". */
    fun confirmPlan(domain: String) {
        scope.launch {
            storeMutex.withLock {
                val plan = stored.proposals[domain] ?: return@withLock
                activateLocked(plan, sendConfirm = true)
            }
        }
    }

    /** L'utente rifiuta la proposta (l'agent può elaborarne un'altra). */
    /** "Elimina programma": sparisce subito qui, poi il server lo elimina e avvisa gli altri telefoni. */
    fun deletePlan(domain: String) {
        removePlanLocally(domain)
        if (!socket.send(Envelope.of(MsgType.PLAN_DELETE, com.alfred.app.net.PlanDomain(domain)))) {
            scope.launch { _errors.emit("Eliminato sul telefono: lo elimino anche sul server appena sei collegato") }
            pendingDeletes += domain
        }
    }

    private val pendingDeletes = Collections.synchronizedSet(mutableSetOf<String>())

    /** Programma attivo e proposta del dominio rimossi, promemoria ricalcolati (lo storico resta). */
    private fun removePlanLocally(domain: String) {
        scope.launch {
            storeMutex.withLock {
                ready.await()
                if (domain !in stored.active && domain !in stored.proposals) return@withLock
                stored = stored.copy(active = stored.active - domain, proposals = stored.proposals - domain)
                persistAndReschedule()
                publishPlans()
                Notifications.cancelProposal(appContext, domain)
            }
        }
    }

    fun rejectPlan(domain: String) {
        scope.launch {
            storeMutex.withLock {
                val plan = stored.proposals[domain] ?: return@withLock
                val id = plan.key()
                stored = stored.copy(
                    proposals = stored.proposals - domain,
                    rejected = (stored.rejected + id).takeLast(50),
                )
                planStore.save(stored)
                publishPlans()
                Notifications.cancelProposal(appContext, domain)
                socket.send(Envelope.of(MsgType.PLAN_CONFIRM, PlanConfirm(domain, id, accepted = false)))
            }
        }
    }

    private suspend fun activateLocked(plan: WeekPlan, sendConfirm: Boolean) {
        val domain = plan.domain
        stored = stored.copy(
            active = stored.active + (domain to plan.copy(status = "active")),
            proposals = stored.proposals - domain,
        )
        val specs = persistAndReschedule()
        Notifications.cancelProposal(appContext, domain)
        if (sendConfirm) {
            val s = settingsRepo.settings.first()
            socket.send(
                Envelope.of(
                    MsgType.PLAN_CONFIRM,
                    PlanConfirm(
                        domain = domain,
                        planId = plan.key(),
                        accepted = true,
                        localReminders = true,
                        leadMinutes = s.reminderLeadMinutes,
                        reminders = specs.filter { it.domain == domain },
                    ),
                )
            )
        }
    }

    private suspend fun persistAndReschedule(): List<com.alfred.app.net.ReminderSpec> {
        planStore.save(stored)
        val s = settingsRepo.settings.first()
        val specs = scheduler.reschedule(stored.active.values, s.reminderLeadMinutes, s.remindersEnabled, s.mealCheck)
        publishPlans() // dopo il reschedule: la UI legge subito il numero di promemoria
        return specs
    }

    private fun publishPlans() {
        _plans.value = stored.active
        _proposals.value = stored.proposals
    }

    // ======================= Concierge =======================

    fun requestConcierge(type: String? = null, city: String? = null, query: String? = null) {
        _loading.update { it + Domain.CONCIERGE }
        scope.launch {
            val s = settingsRepo.settings.first()
            // città scelta a mano > posizione del telefono > città salvata
            val here = if (city == null && s.conciergeUseLocation) refreshLocation() else null
            val c = city ?: here?.city ?: s.conciergeCity
            socket.send(Envelope.of(MsgType.CONCIERGE_REQUEST, ConciergeRequest(
                type, c, query?.trim()?.ifBlank { null },
                lat = here?.takeIf { it.city != null }?.lat, lng = here?.takeIf { it.city != null }?.lng,
            )))
        }
    }

    /**
     * Posizione attuale (riusata per 10 minuti) e invio al server, così anche in chat "vicino a me"
     * funziona. Senza permesso restituisce null e non chiede nulla: il permesso lo chiede la schermata.
     */
    /** App tornata in primo piano: posizione aggiornata (al massimo una richiesta ogni 10 minuti). */
    fun onAppForeground() {
        scope.launch { if (settingsRepo.settings.first().shareLocation) refreshLocation() }
        syncHealth()
    }

    suspend fun refreshLocation(force: Boolean = false): com.alfred.app.location.Here? {
        val cached = _here.value
        if (!force && cached != null && System.currentTimeMillis() - cached.ts < 10 * 60_000L) return cached
        val fresh = com.alfred.app.location.LocationHelper.current(appContext) ?: return cached
        _here.value = fresh
        socket.send(Envelope.of(MsgType.DEVICE_LOCATION,
            com.alfred.app.net.DeviceLocation(fresh.lat, fresh.lng, fresh.city, fresh.ts)))
        return fresh
    }

    // ---------- prenotazioni: proposta → consenso → esecuzione ----------

    fun requestBooking(card: ConciergeCard, req: com.alfred.app.net.BookRequest) {
        _booking.value = BookingFlow.Requesting(card.title)
        if (!socket.send(Envelope.of(MsgType.CONCIERGE_BOOK, req))) {
            _booking.value = BookingFlow.Failed("Serve la connessione al server per prenotare")
        }
    }

    /** Unico punto che invia consent = true: chiamato solo dal pulsante di conferma nell'app. */
    fun confirmBooking(proposal: com.alfred.app.net.BookingProposal) {
        _booking.value = BookingFlow.Executing(proposal)
        socket.send(Envelope.of(MsgType.CONCIERGE_BOOK_CONFIRM, com.alfred.app.net.BookConfirm(proposal.proposalId, consent = true)))
    }

    fun cancelBooking(proposal: com.alfred.app.net.BookingProposal) {
        socket.send(Envelope.of(MsgType.CONCIERGE_BOOK_CANCEL, com.alfred.app.net.BookCancel(proposal.proposalId)))
        _booking.value = null
    }

    fun dismissBooking() { _booking.value = null }

    // ---------- azioni di Agenda e Comunicazioni: proposta → consenso → esecuzione ----------

    /** Unico punto che invia consent = true per eventi ed email: chiamato solo dal pulsante "Conferma". */
    fun confirmAction(p: com.alfred.app.net.ActionProposal) {
        _action.value = ActionFlow.Executing(p)
        if (!socket.send(Envelope.of(MsgType.ACTION_CONFIRM, com.alfred.app.net.ActionConfirm(p.proposalId, consent = true)))) {
            _action.value = ActionFlow.Failed("Serve la connessione al server per confermare")
        }
    }

    fun cancelAction(p: com.alfred.app.net.ActionProposal) {
        socket.send(Envelope.of(MsgType.ACTION_CANCEL, com.alfred.app.net.ActionCancel(p.proposalId)))
        nextAction()
    }

    fun dismissAction() { nextAction() }

    /** Nuova card dal server: se un'altra è aperta va in coda. Le card rimandate al ricollegamento non si doppiano. */
    private fun enqueueAction(p: com.alfred.app.net.ActionProposal): Unit = synchronized(actionQueue) {
        val cur = _action.value
        val curId = when (cur) {
            is ActionFlow.Proposed -> cur.proposal.proposalId
            is ActionFlow.Executing -> cur.proposal.proposalId
            else -> null
        }
        if (curId == p.proposalId || actionQueue.any { it.proposalId == p.proposalId }) return@synchronized
        if (cur == null) _action.value = ActionFlow.Proposed(p) else actionQueue.addLast(p)
        _actionWaiting.value = actionQueue.size
        Unit
    }

    /** Chiude la card corrente e apre la prossima ancora valida. */
    private fun nextAction(): Unit = synchronized(actionQueue) {
        val now = System.currentTimeMillis()
        var next: com.alfred.app.net.ActionProposal? = null
        while (next == null && actionQueue.isNotEmpty()) {
            val p = actionQueue.removeFirst()
            if ((p.expiresAt ?: Long.MAX_VALUE) > now) next = p
        }
        _action.value = next?.let { ActionFlow.Proposed(it) }
        _actionWaiting.value = actionQueue.size
        Unit
    }

    /** Esito di una card: quella aperta mostra il risultato; una in coda (decisa altrove) sparisce dalla coda. */
    private fun onActionResult(r: com.alfred.app.net.ActionResult): Unit = synchronized(actionQueue) {
        if (actionQueue.removeAll { it.proposalId == r.proposalId }) {
            _actionWaiting.value = actionQueue.size
            return@synchronized
        }
        val cur = _action.value
        val curId = (cur as? ActionFlow.Proposed)?.proposal?.proposalId ?: (cur as? ActionFlow.Executing)?.proposal?.proposalId
        if (curId != null && curId != r.proposalId) return@synchronized   // esito di un'altra card già chiusa
        when (r.status) {
            "cancelled" -> nextAction()
            "failed" -> { _action.value = ActionFlow.Failed(r.message) }
            else -> { _action.value = ActionFlow.Done(r) }
        }
        Unit
    }

    // ---------- ricette ----------

    fun requestRecipe(item: com.alfred.app.net.PlanItem) {
        val key = "${item.title}|${item.detail}"
        recipeCache[key]?.let { _recipe.value = RecipeState.Ready(it); return }
        val id = UUID.randomUUID().toString()
        _recipe.value = RecipeState.Loading(id, item.title)
        val req = com.alfred.app.net.RecipeRequest(item.title, item.detail, item.kcalOrParsed())
        if (!socket.send(Envelope.of(MsgType.RECIPE_REQUEST, req, id))) {
            _recipe.value = RecipeState.Failed(item.title, "Serve la connessione al server")
            return
        }
        pendingRecipeKeys[id] = key
        scope.launch {
            delay(60_000)
            val cur = _recipe.value
            if (cur is RecipeState.Loading && cur.requestId == id) {
                _recipe.value = RecipeState.Failed(item.title, "Il server non ha risposto, riprova")
            }
        }
    }

    fun dismissRecipe() { _recipe.value = null }

    // ---------- spiegazione esercizi ----------

    private val _exercise = MutableStateFlow<ExerciseState?>(null)
    val exercise: StateFlow<ExerciseState?> = _exercise.asStateFlow()
    private val exerciseCache = mutableMapOf<String, com.alfred.app.net.ExerciseData>()
    private val pendingExerciseKeys = Collections.synchronizedMap(mutableMapOf<String, String>())

    fun requestExercise(item: com.alfred.app.net.PlanItem) {
        val key = "${item.title}|${item.detail}"
        exerciseCache[key]?.let { _exercise.value = ExerciseState.Ready(it); return }
        val id = UUID.randomUUID().toString()
        _exercise.value = ExerciseState.Loading(id, item.title)
        val req = com.alfred.app.net.ExerciseRequest(item.title, item.detail ?: item.tag)
        if (!socket.send(Envelope.of(MsgType.EXERCISE_REQUEST, req, id))) {
            _exercise.value = ExerciseState.Failed(item.title, "Serve la connessione al server")
            return
        }
        pendingExerciseKeys[id] = key
        scope.launch {
            delay(60_000)
            val cur = _exercise.value
            if (cur is ExerciseState.Loading && cur.requestId == id) {
                _exercise.value = ExerciseState.Failed(item.title, "Il server non ha risposto, riprova")
            }
        }
    }

    fun dismissExercise() { _exercise.value = null }

    // ---------- resoconti mensili ----------

    private val _reports = MutableStateFlow<com.alfred.app.net.ReportsData?>(null)
    val reports: StateFlow<com.alfred.app.net.ReportsData?> = _reports.asStateFlow()

    fun requestReports() { socket.send(Envelope(type = MsgType.REPORTS_REQUEST)) }

    /** Prepara adesso il resoconto (null = il mese scorso): 3 chiamate al modello, qualche secondo. */
    fun generateReport(month: String? = null) {
        if (!socket.send(Envelope.of(MsgType.REPORT_GENERATE, com.alfred.app.net.ReportGenerate(month)))) {
            scope.launch { _errors.emit("Serve la connessione al server per preparare il resoconto") }
        }
    }

    // ---------- cronologia della chat ----------

    private val _hasOlder = MutableStateFlow(false)
    /** Sul server ci sono messaggi più vecchi di quelli mostrati. */
    val hasOlder: StateFlow<Boolean> = _hasOlder.asStateFlow()

    /** "Mostra messaggi precedenti": i 20 prima del più vecchio mostrato (in cima alla chat). */
    fun loadOlder() {
        val oldest = _messages.value.filter { it.ts > 0 }.minOfOrNull { it.ts } ?: System.currentTimeMillis()
        _hasOlder.value = false   // il pulsante sparisce finché non arriva la risposta
        socket.send(Envelope.of(MsgType.CHAT_HISTORY_REQUEST, com.alfred.app.net.HistoryRequest(before = oldest, limit = 20)))
    }

    /** Nuova conversazione: svuota la chat qui e sul server (profilo, ricordi e programmi restano). */
    fun clearChat() {
        if (!socket.send(Envelope(type = MsgType.CHAT_CLEAR))) {
            scope.launch { _errors.emit("Serve la connessione al server per iniziare una nuova conversazione") }
        }
    }

    // ---------- ricettario di famiglia ----------

    private val _recipes = MutableStateFlow<com.alfred.app.net.RecipesData?>(null)
    val recipes: StateFlow<com.alfred.app.net.RecipesData?> = _recipes.asStateFlow()

    fun requestRecipes() { socket.send(Envelope(type = MsgType.RECIPES_REQUEST)) }

    fun updateRecipes(u: com.alfred.app.net.RecipesUpdate) {
        if (!socket.send(Envelope.of(MsgType.RECIPES_UPDATE, u))) {
            scope.launch { _errors.emit("Serve la connessione al server per il ricettario") }
        }
    }

    // ---------- peso, altezza e BMI ----------

    private val _body = MutableStateFlow<com.alfred.app.net.BodyData?>(null)
    val body: StateFlow<com.alfred.app.net.BodyData?> = _body.asStateFlow()

    fun requestBody() { socket.send(Envelope(type = MsgType.BODY_REQUEST)) }

    // ---------- consumi AI ----------
    private val _usage = MutableStateFlow<com.alfred.app.net.UsageData?>(null)
    val usage: StateFlow<com.alfred.app.net.UsageData?> = _usage.asStateFlow()
    fun requestUsage(days: Int, onlyMe: Boolean = false) {
        socket.send(Envelope.of(MsgType.USAGE_REQUEST, com.alfred.app.net.UsageRequest(days, onlyMe)))
    }

    // ---------- autonomia ----------
    // obiettivi lunghi: elenco, avanzamento, diario (goals.py)
    private val _goals = MutableStateFlow<com.alfred.app.net.GoalsData?>(null)
    val goals: StateFlow<com.alfred.app.net.GoalsData?> = _goals.asStateFlow()
    fun requestGoals() { socket.send(Envelope(type = MsgType.GOALS_REQUEST)) }
    fun goalAction(id: Long, action: String) =
        socket.send(Envelope.of(MsgType.GOALS_ACTION, com.alfred.app.net.GoalAction(id, action)))

    private val _autonomy = MutableStateFlow<com.alfred.app.net.AutonomyData?>(null)
    val autonomy: StateFlow<com.alfred.app.net.AutonomyData?> = _autonomy.asStateFlow()
    private val _autoDone = MutableStateFlow<List<com.alfred.app.net.AutonomyDone>>(emptyList())
    /** Azioni fatte da sole in questa sessione, mostrate in chat con "Annulla" finché non le chiudi. */
    val autoDone: StateFlow<List<com.alfred.app.net.AutonomyDone>> = _autoDone.asStateFlow()
    private val _autonomyNote = MutableStateFlow<String?>(null)
    val autonomyNote: StateFlow<String?> = _autonomyNote.asStateFlow()
    fun requestAutonomy() { socket.send(Envelope(type = MsgType.AUTONOMY_REQUEST)) }
    fun autonomyUndo(logId: Long) {
        socket.send(Envelope.of(MsgType.AUTONOMY_UNDO, com.alfred.app.net.AutonomyUndo(logId)))
        _autoDone.update { l -> l.filterNot { it.logId == logId } }
    }
    fun dismissAutoDone(logId: Long) { _autoDone.update { l -> l.filterNot { it.logId == logId } } }
    fun autonomyRule(id: Long, enabled: Boolean? = null, delete: Boolean = false) =
        socket.send(Envelope.of(MsgType.AUTONOMY_RULE, com.alfred.app.net.AutonomyToggle(id, enabled, delete.takeIf { it })))
    fun triggerUpdate(id: Long, enabled: Boolean? = null, delete: Boolean = false) =
        socket.send(Envelope.of(MsgType.TRIGGER_UPDATE, com.alfred.app.net.AutonomyToggle(id, enabled, delete.takeIf { it })))
    fun routineUpdate(on: Boolean) =
        socket.send(Envelope.of(MsgType.ROUTINE_UPDATE, com.alfred.app.net.RoutineUpdate(on)))

    fun lessonUpdate(id: Long, action: String) =
        socket.send(Envelope.of(MsgType.LESSON_UPDATE, com.alfred.app.net.LessonUpdate(id, action)))
    fun clearAutonomyNote() { _autonomyNote.value = null }

    // ---------- costruzione dei modelli 3D in diretta ----------
    private val _cadBuild = MutableStateFlow<com.alfred.app.net.CadProgress?>(null)
    val cadBuild: StateFlow<com.alfred.app.net.CadProgress?> = _cadBuild.asStateFlow()
    fun dismissCadBuild() { _cadBuild.value = null }

    // ---------- scansione del corpo ----------
    sealed interface BodyScanState {
        data object Idle : BodyScanState
        data object Running : BodyScanState
        data class Done(val result: com.alfred.app.net.BodyScanResult) : BodyScanState
        data class Failed(val message: String) : BodyScanState
    }

    private val _bodyScan = MutableStateFlow<BodyScanState>(BodyScanState.Idle)
    val bodyScan: StateFlow<BodyScanState> = _bodyScan.asStateFlow()
    private val _bodyScans = MutableStateFlow<List<com.alfred.app.net.BodyScan>>(emptyList())
    val bodyScans: StateFlow<List<com.alfred.app.net.BodyScan>> = _bodyScans.asStateFlow()
    private var bodyScanTimeout: Job? = null

    fun runBodyScan(req: com.alfred.app.net.BodyScanRun) {
        if (!socket.send(Envelope.of(MsgType.BODYSCAN_RUN, req))) {
            _bodyScan.value = BodyScanState.Failed("Serve la connessione al server per la scansione")
            return
        }
        _bodyScan.value = BodyScanState.Running
        bodyScanTimeout?.cancel()
        bodyScanTimeout = scope.launch {
            delay(180_000)
            if (_bodyScan.value == BodyScanState.Running) {
                _bodyScan.value = BodyScanState.Failed("Il server non ha risposto in tempo, riprova")
            }
        }
    }

    fun resetBodyScan() { _bodyScan.value = BodyScanState.Idle }
    fun requestBodyScans() { socket.send(Envelope(type = MsgType.BODYSCAN_LIST)) }
    fun deleteBodyScan(id: Long?) {
        if (!socket.send(Envelope.of(MsgType.BODYSCAN_DELETE, com.alfred.app.net.BodyScanDelete(id)))) {
            scope.launch { _errors.emit("Serve la connessione al server per cancellare") }
        }
    }

    fun updateBody(u: com.alfred.app.net.BodyUpdate) {
        if (!socket.send(Envelope.of(MsgType.BODY_UPDATE, u))) {
            scope.launch { _errors.emit("Serve la connessione al server per salvare peso e altezza") }
        }
    }

    // ---------- documenti personali (fuori dai modelli) ----------

    private val _documents = MutableStateFlow<com.alfred.app.net.DocumentsData?>(null)
    val documents: StateFlow<com.alfred.app.net.DocumentsData?> = _documents.asStateFlow()

    fun requestDocuments() { socket.send(Envelope(type = MsgType.DOCUMENTS_REQUEST)) }

    fun updateDocuments(u: com.alfred.app.net.DocumentsUpdate): Boolean {
        val sent = socket.send(Envelope.of(MsgType.DOCUMENTS_UPDATE, u))
        if (!sent) scope.launch { _errors.emit("Serve la connessione al server per salvare il documento") }
        return sent
    }

    // ---------- studio (personale) ----------

    // modalità ripasso: la sessione preparata dal server e il rapporto finale
    private val _studySession = MutableStateFlow<com.alfred.app.net.StudySession?>(null)
    val studySession: StateFlow<com.alfred.app.net.StudySession?> = _studySession.asStateFlow()
    private val _studyReport = MutableStateFlow<com.alfred.app.net.StudyReport?>(null)
    val studyReport: StateFlow<com.alfred.app.net.StudyReport?> = _studyReport.asStateFlow()
    fun closeStudySession() { _studySession.value = null; _studyReport.value = null; requestStudy() }
    // PDF preparati dal Tutor in chat: card con "Apri" e "Condividi"
    private val _studyPdfs = MutableStateFlow<List<com.alfred.app.net.StudyPdf>>(emptyList())
    val studyPdfs: StateFlow<List<com.alfred.app.net.StudyPdf>> = _studyPdfs.asStateFlow()
    fun dismissStudyPdf(p: com.alfred.app.net.StudyPdf) { _studyPdfs.update { l -> l - p } }
    private val _study = MutableStateFlow<com.alfred.app.net.StudyData?>(null)
    val study: StateFlow<com.alfred.app.net.StudyData?> = _study.asStateFlow()

    fun requestStudy() { socket.send(Envelope(type = MsgType.STUDY_REQUEST)) }

    fun updateStudy(u: com.alfred.app.net.StudyUpdate): Boolean {
        val sent = socket.send(Envelope.of(MsgType.STUDY_UPDATE, u))
        if (!sent) scope.launch { _errors.emit("Serve la connessione al server per salvare i progressi") }
        return sent
    }

    // ---------- seconda entrata (card nella sezione Business) ----------

    private val _income = MutableStateFlow<com.alfred.app.net.IncomeData?>(null)
    val income: StateFlow<com.alfred.app.net.IncomeData?> = _income.asStateFlow()

    fun requestIncome() { socket.send(Envelope(type = MsgType.INCOME_REQUEST)) }

    // ---------- clienti potenziali (sezione Clienti) ----------

    private val _leads = MutableStateFlow<List<com.alfred.app.net.LeadItem>?>(null)
    val leads: StateFlow<List<com.alfred.app.net.LeadItem>?> = _leads.asStateFlow()

    fun requestLeads() { socket.send(Envelope(type = MsgType.LEADS_REQUEST)) }

    /** op: "status" (con status), "block" (non contattare), "delete". */
    fun leadOp(id: Long, op: String, status: String? = null) {
        if (!socket.send(Envelope.of(MsgType.LEADS_UPDATE, com.alfred.app.net.LeadOp(id, op, status)))) {
            scope.launch { _errors.emit("Serve la connessione") }
        }
    }

    // ---------- fili aperti: card «Riprendi» ----------

    private val _threads = MutableStateFlow<List<com.alfred.app.net.ThreadItem>>(emptyList())
    val threads: StateFlow<List<com.alfred.app.net.ThreadItem>> = _threads.asStateFlow()

    fun requestThreads() { socket.send(Envelope(type = MsgType.THREADS_REQUEST)) }

    /** op: "done" (fatto) oppure "dismiss" (non mi interessa più). Tolto subito, il server conferma con la lista. */
    fun closeThread(id: Long, op: String) {
        if (!socket.send(Envelope.of(MsgType.THREADS_UPDATE, com.alfred.app.net.ThreadRef(id, op)))) {
            scope.launch { _errors.emit("Serve la connessione") }
            return
        }
        _threads.update { l -> l.filterNot { it.id == id } }
    }

    // ---------- piani di business ----------

    private val _businessPlans = MutableStateFlow<List<com.alfred.app.net.BusinessPlan>?>(null)
    val businessPlans: StateFlow<List<com.alfred.app.net.BusinessPlan>?> = _businessPlans.asStateFlow()
    /** Piano aperto con sintesi e tabelle (arriva con business.item dopo business.get). */
    private val _openBusiness = MutableStateFlow<com.alfred.app.net.BusinessPlan?>(null)
    val openBusiness: StateFlow<com.alfred.app.net.BusinessPlan?> = _openBusiness.asStateFlow()
    private var wantedBusiness: Long? = null

    fun requestBusinessPlans() { socket.send(Envelope(type = MsgType.BUSINESS_REQUEST)) }

    fun openBusiness(id: Long) {
        wantedBusiness = id
        if (!socket.send(Envelope.of(MsgType.BUSINESS_GET, com.alfred.app.net.BusinessRef(id)))) {
            scope.launch { _errors.emit("Serve la connessione per aprire il piano") }
        }
    }

    fun closeBusiness() { wantedBusiness = null; _openBusiness.value = null }

    /** op: "delete" (dopo la conferma nell'app) oppure "drive" (PDF in Drive › Alfred › Business). */
    fun businessOp(id: Long, op: String) {
        if (!socket.send(Envelope.of(MsgType.BUSINESS_UPDATE, com.alfred.app.net.BusinessRef(id, op)))) {
            scope.launch { _errors.emit("Serve la connessione") }
            return
        }
        if (op == "delete" && wantedBusiness == id) closeBusiness()
    }

    // ---------- ricerche approfondite ----------

    private val _researches = MutableStateFlow<List<com.alfred.app.net.ResearchItem>?>(null)
    val researches: StateFlow<List<com.alfred.app.net.ResearchItem>?> = _researches.asStateFlow()
    /** Ricerca aperta con il rapporto completo (arriva con research.item dopo research.get). */
    private val _openResearch = MutableStateFlow<com.alfred.app.net.ResearchItem?>(null)
    val openResearch: StateFlow<com.alfred.app.net.ResearchItem?> = _openResearch.asStateFlow()
    private var wantedResearch: Long? = null

    fun requestResearches() { socket.send(Envelope(type = MsgType.RESEARCH_REQUEST)) }

    fun openResearch(id: Long) {
        wantedResearch = id
        if (!socket.send(Envelope.of(MsgType.RESEARCH_GET, com.alfred.app.net.ResearchRef(id)))) {
            scope.launch { _errors.emit("Serve la connessione per aprire la ricerca") }
        }
    }

    fun closeResearch() { wantedResearch = null; _openResearch.value = null }

    fun researchOp(id: Long, op: String) {
        if (!socket.send(Envelope.of(MsgType.RESEARCH_UPDATE, com.alfred.app.net.ResearchRef(id, op)))) {
            scope.launch { _errors.emit("Serve la connessione") }
        }
        if (op == "delete" && wantedResearch == id) closeResearch()
    }

    private fun upsertResearch(r: com.alfred.app.net.ResearchItem) {
        val light = r.copy(report = null, sourceList = emptyList())
        _researches.update { list ->
            val cur = list.orEmpty()
            if (cur.any { it.id == r.id }) cur.map { if (it.id == r.id) light else it } else listOf(light) + cur
        }
        if (r.report != null && wantedResearch == r.id) _openResearch.value = r
    }

    // ---------- officina (personale) ----------

    private val _projects = MutableStateFlow<com.alfred.app.net.ProjectsData?>(null)
    val projects: StateFlow<com.alfred.app.net.ProjectsData?> = _projects.asStateFlow()

    fun requestProjects() { socket.send(Envelope(type = MsgType.PROJECTS_REQUEST)) }

    fun updateProject(u: com.alfred.app.net.ProjectUpdate): Boolean {
        val sent = socket.send(Envelope.of(MsgType.PROJECTS_UPDATE, u))
        if (!sent) scope.launch { _errors.emit("Serve la connessione al server per aggiornare il progetto") }
        return sent
    }

    // ---------- salute: Health Connect → riepiloghi giornalieri ----------

    private var lastHealthSync = 0L

    /** Invia gli ultimi 7 giorni se l'utente condivide i dati; al massimo ogni 30 minuti (force: subito). */
    fun syncHealth(force: Boolean = false) = scope.launch {
        if (!settingsRepo.settings.first().shareHealth) return@launch
        val now = System.currentTimeMillis()
        if (!force && now - lastHealthSync < 30 * 60_000L) return@launch
        val days = runCatching { com.alfred.app.health.HealthSync.readDays(appContext, 7) }.getOrDefault(emptyList())
        if (days.isEmpty()) return@launch
        if (socket.send(Envelope.of(MsgType.HEALTH_SYNC, com.alfred.app.net.HealthSyncPayload(days)))) lastHealthSync = now
    }

    /** Condivisione spenta: il server cancella i riepiloghi. */
    fun clearHealth() {
        lastHealthSync = 0L
        if (!socket.send(Envelope.of(MsgType.HEALTH_SYNC, com.alfred.app.net.HealthSyncPayload(clear = true)))) {
            scope.launch { _errors.emit("Senza connessione: i dati salute sul server verranno cancellati alla prossima") }
            pendingHealthClear = true
        }
    }
    private var pendingHealthClear = false

    // ---------- comandi dal server: sveglie, timer, «Non disturbare» (device/DeviceCommands.kt) ----------

    private fun answerDeviceCommand(c: com.alfred.app.net.DeviceCommand) = scope.launch(Dispatchers.IO) {
        val res = com.alfred.app.device.DeviceCommands.handle(appContext, c.reqId, c.cmd, c.args)
        socket.send(Envelope.of(MsgType.DEVICE_RESULT, res))
    }

    /** «Silenzioso durante gli impegni»: il server deve saperlo per mandare le finestre dell'agenda. */
    fun sendDeviceSettings(dndMeetings: Boolean) {
        socket.send(Envelope.of(MsgType.DEVICE_SETTINGS, com.alfred.app.net.DeviceSettings(dndMeetings)))
    }

    // ---------- rubrica: ricerca su richiesta del server e compleanni ----------

    private var lastContactsSync = 0L
    private var pendingContactsClear = false

    /** Il server chiede un nome: si risponde con al massimo 5 contatti, solo se la rubrica è accesa. */
    private fun answerContactsLookup(req: com.alfred.app.net.ContactsLookup) = scope.launch(Dispatchers.IO) {
        val on = settingsRepo.settings.first().shareContacts && com.alfred.app.contacts.PhoneContacts.granted(appContext)
        val res = if (!on) com.alfred.app.net.ContactsResult(req.reqId, error = "off")
        else runCatching { com.alfred.app.contacts.PhoneContacts.search(appContext, req.query) }.fold(
            { com.alfred.app.net.ContactsResult(req.reqId, it) },
            { com.alfred.app.net.ContactsResult(req.reqId, error = "failed") },
        )
        socket.send(Envelope.of(MsgType.CONTACTS_RESULT, res))
    }

    /** Compleanni della rubrica al server: al massimo una volta al giorno (force: subito). */
    fun syncContacts(force: Boolean = false) = scope.launch(Dispatchers.IO) {
        if (!settingsRepo.settings.first().shareContacts || !com.alfred.app.contacts.PhoneContacts.granted(appContext)) {
            return@launch
        }
        val now = System.currentTimeMillis()
        if (!force && now - lastContactsSync < 24 * 3600_000L) return@launch
        val bds = runCatching { com.alfred.app.contacts.PhoneContacts.birthdays(appContext) }.getOrNull() ?: return@launch
        if (socket.send(Envelope.of(MsgType.CONTACTS_SYNC, com.alfred.app.net.ContactsSync(bds)))) lastContactsSync = now
    }

    /** Rubrica spenta: il server cancella i compleanni. */
    fun clearContacts() {
        lastContactsSync = 0L
        if (!socket.send(Envelope.of(MsgType.CONTACTS_SYNC, com.alfred.app.net.ContactsSync(clear = true)))) {
            pendingContactsClear = true
        }
    }

    // ---------- dispensa (condivisa dalla famiglia) e codici a barre ----------

    private val _pantry = MutableStateFlow<List<com.alfred.app.net.PantryItem>?>(null)
    val pantry: StateFlow<List<com.alfred.app.net.PantryItem>?> = _pantry.asStateFlow()
    private val _product = MutableStateFlow<ProductState?>(null)
    val product: StateFlow<ProductState?> = _product.asStateFlow()

    fun requestPantry() { socket.send(Envelope(type = MsgType.PANTRY_REQUEST)) }

    fun updatePantry(u: com.alfred.app.net.PantryUpdate): Boolean {
        val sent = socket.send(Envelope.of(MsgType.PANTRY_UPDATE, u))
        if (!sent) scope.launch { _errors.emit("Serve la connessione al server per aggiornare la dispensa") }
        return sent
    }

    /** Codice letto dallo scanner → prodotto. [expiry] = scadenza già letta da un codice 2D GS1, se c'era. */
    fun lookupProduct(barcode: String, expiry: String? = null) {
        val id = UUID.randomUUID().toString()
        _product.value = ProductState.Loading(id, barcode, expiry)
        if (!socket.send(Envelope.of(MsgType.PRODUCT_LOOKUP, com.alfred.app.net.ProductLookup(barcode), id))) {
            _product.value = ProductState.Ready(com.alfred.app.net.ProductData(barcode = barcode), expiry)
            return
        }
        scope.launch {
            delay(12_000)
            val cur = _product.value
            if (cur is ProductState.Loading && cur.requestId == id) {
                _product.value = ProductState.Ready(com.alfred.app.net.ProductData(barcode = barcode, error = "timeout"), expiry)
            }
        }
    }

    /** Inserimento a mano, senza codice. */
    fun manualProduct() { _product.value = ProductState.Ready(com.alfred.app.net.ProductData(), null) }

    fun dismissProduct() { _product.value = null }

    /** Notifica "Hai mangiato? → Altro": apre lo scanner del cibo nella schermata Nutrizionista. */
    private val _openFoodScanner = MutableStateFlow(false)
    val openFoodScanner: StateFlow<Boolean> = _openFoodScanner.asStateFlow()
    fun requestFoodScanner(open: Boolean = true) { _openFoodScanner.value = open }

    // ---------- viaggi (condivisi dalla famiglia) ----------

    private val _trips = MutableStateFlow<List<com.alfred.app.net.Trip>?>(null) // null = mai caricati
    val trips: StateFlow<List<com.alfred.app.net.Trip>?> = _trips.asStateFlow()

    fun requestTrips() {
        if (socket.send(Envelope(type = MsgType.TRIP_REQUEST))) _loading.update { it + Domain.TRIP }
    }

    fun updateTrip(u: com.alfred.app.net.TripUpdate): Boolean {
        if (u.op == "check" || u.op == "uncheck") _trips.update { list ->
            list?.map { t ->
                if (t.id != u.tripId) t
                else t.copy(checklist = t.checklist.map { c -> if (c.id == u.id) c.copy(checked = u.op == "check") else c })
            }
        }
        val sent = socket.send(Envelope.of(MsgType.TRIP_UPDATE, u))
        if (!sent) scope.launch { _errors.emit("Serve la connessione al server per aggiornare il viaggio") }
        return sent
    }

    // ---------- lista della spesa (condivisa dalla famiglia) ----------

    private val _shopping = MutableStateFlow<List<com.alfred.app.net.ShoppingItem>?>(null) // null = mai caricata
    val shopping: StateFlow<List<com.alfred.app.net.ShoppingItem>?> = _shopping.asStateFlow()

    fun requestShopping() {
        if (socket.send(Envelope(type = MsgType.SHOPPING_REQUEST))) _loading.update { it + Domain.SHOPPING }
    }

    fun updateShopping(u: com.alfred.app.net.ShoppingUpdate): Boolean {
        // spunta subito in locale: la lista vera arriva dal server un attimo dopo
        if (u.op == "check" || u.op == "uncheck") _shopping.update { list ->
            list?.map { if (it.id == u.id) it.copy(checked = u.op == "check") else it }
        }
        val sent = socket.send(Envelope.of(MsgType.SHOPPING_UPDATE, u))
        if (!sent) scope.launch { _errors.emit("Serve la connessione al server per aggiornare la lista") }
        else if (u.op == "from_plan") _loading.update { it + Domain.SHOPPING }
        return sent
    }
    private val pendingRecipeKeys = Collections.synchronizedMap(mutableMapOf<String, String>())

    // ---------- account Google ----------

    fun connectGoogle(): Boolean = socket.send(Envelope(type = MsgType.GOOGLE_CONNECT))
    fun disconnectGoogle(): Boolean = socket.send(Envelope(type = MsgType.GOOGLE_DISCONNECT))
    fun refreshGoogleStatus() { socket.send(Envelope(type = MsgType.GOOGLE_STATUS_REQUEST)) }

    private fun briefingConfig(s: AppSettings) = com.alfred.app.net.BriefingConfig(
        morning = com.alfred.app.net.BriefingSlot(s.briefingMorning, s.briefingMorningTime),
        evening = com.alfred.app.net.BriefingSlot(s.briefingEvening, s.briefingEveningTime),
        proactive = s.proactive,
    )

    // ======================= Foto del cibo =======================

    /** Invia la foto (JPEG già ridimensionato) all'agent nutrizionista per l'analisi. */
    /** Pasto scritto a mano: stessa analisi della foto, ma dalla descrizione (porzioni tipiche se non indicate). */
    fun analyzeFoodText(text: String, mealHint: String?) {
        if (socket.state.value != ConnectionState.CONNECTED) {
            _food.value = FoodAnalysis.Failed("Senza connessione non posso stimare le calorie: inseriscile a mano")
            return
        }
        val requestId = UUID.randomUUID().toString()
        _food.value = FoodAnalysis.Analyzing(requestId)
        socket.send(Envelope.of(MsgType.FOOD_ANALYZE, FoodAnalyze(text = text.trim(), mealHint = mealHint), requestId))
        foodTimeout?.cancel()
        foodTimeout = scope.launch {
            delay(FOOD_TIMEOUT_MS)
            if ((_food.value as? FoodAnalysis.Analyzing)?.requestId == requestId) {
                _food.value = FoodAnalysis.Failed("Il server non ha risposto in tempo, riprova")
            }
        }
    }

    /** Un solo alimento corretto o aggiunto a mano («pane 50 g»): risposta a parte, non tocca l'analisi in corso. */
    private val foodLookups = java.util.concurrent.ConcurrentHashMap<String, kotlinx.coroutines.CompletableDeferred<FoodResult>>()

    suspend fun lookupFoodItem(text: String): List<FoodItem>? {
        if (socket.state.value != ConnectionState.CONNECTED) return null
        val requestId = UUID.randomUUID().toString()
        val wait = kotlinx.coroutines.CompletableDeferred<FoodResult>()
        foodLookups[requestId] = wait
        try {
            if (!socket.send(Envelope.of(MsgType.FOOD_ANALYZE, FoodAnalyze(text = text.trim()), requestId))) return null
            return kotlinx.coroutines.withTimeoutOrNull(FOOD_TIMEOUT_MS) { wait.await() }?.items
        } finally {
            foodLookups.remove(requestId)
        }
    }

    /** Il server ricorda la correzione e la usa nelle foto successive (alfred_food/corrections.py). */
    fun sendFoodCorrection(wrong: String, right: String) {
        if (wrong.isNotBlank() && right.isNotBlank() && !wrong.equals(right, ignoreCase = true)) {
            socket.send(Envelope.of(MsgType.FOOD_CORRECTION, com.alfred.app.net.FoodCorrection(wrong.trim(), right.trim())))
        }
    }

    fun analyzeFood(jpeg: ByteArray, mealHint: String?, plannedKcal: Int?, detected: List<DetectedLabel> = emptyList(),
                    correction: String? = null) {
        if (socket.state.value != ConnectionState.CONNECTED) {
            _food.value = FoodAnalysis.Failed("Serve la connessione al server per analizzare la foto")
            return
        }
        val requestId = UUID.randomUUID().toString()
        val image = android.util.Base64.encodeToString(jpeg, android.util.Base64.NO_WRAP)
        _food.value = FoodAnalysis.Analyzing(requestId)
        // con la correzione («è una carbonara») il server rianalizza la STESSA foto seguendo l'indicazione
        socket.send(Envelope.of(MsgType.FOOD_ANALYZE, FoodAnalyze(image, text = correction?.trim()?.takeIf { it.isNotEmpty() },
            mealHint = mealHint, plannedKcal = plannedKcal, detected = detected.take(5)), requestId))
        foodTimeout?.cancel()
        foodTimeout = scope.launch {
            delay(FOOD_TIMEOUT_MS)
            if ((_food.value as? FoodAnalysis.Analyzing)?.requestId == requestId) {
                _food.value = FoodAnalysis.Failed("Il server non ha risposto in tempo, riprova")
            }
        }
    }

    fun resetFood() {
        foodTimeout?.cancel()
        _food.value = FoodAnalysis.Idle
    }

    /** Per il "✓ Fatto" dalla notifica: aspetta il caricamento dei piani salvati. */
    suspend fun activePlan(domain: String): WeekPlan? {
        ready.await()
        return stored.active[domain]
    }

    // ======================= Push (FCM) =======================

    fun registerPushToken(token: String) {
        scope.launch {
            storeMutex.withLock {
                ready.await()
                stored = stored.copy(fcmToken = token)
                planStore.save(stored)
            }
            sendDeviceRegister(token)
        }
    }

    private fun sendDeviceRegister(token: String) {
        if (!socket.send(Envelope.of(MsgType.DEVICE_REGISTER, DeviceRegister(token, appVersion = BuildConfig.VERSION_NAME)))) {
            com.alfred.app.push.PushManager.status.value = "Token ottenuto: lo invio al server appena è collegato"
        }
    }

    /** Pulsante "Riprova" in Impostazioni: chiede di nuovo il token e lo registra. */
    fun retryPush() = com.alfred.app.push.PushManager.fetchToken(appContext) { registerPushToken(it) }

    fun reconnect() = socket.reconnectNow()

    // ======================= Socket =======================

    private suspend fun syncOnConnect() {
        ready.await()
        // I messaggi accodati offline sono appena partiti
        _messages.update { list ->
            list.map { if (it.status == MsgStatus.PENDING) it.copy(status = MsgStatus.SENT) else it }
        }
        stored.fcmToken?.let(::sendDeviceRegister)
        requestBody()   // fabbisogno per l'obiettivo di kcal e gli avvisi, anche senza aprire il foglio BMI
        // app riaperta: la chat in memoria è vuota → dal server solo i messaggi di oggi (gli altri a richiesta)
        if (_messages.value.isEmpty()) {
            val midnight = java.time.LocalDate.now().atStartOfDay(java.time.ZoneId.systemDefault()).toInstant().toEpochMilli()
            socket.send(Envelope.of(MsgType.CHAT_HISTORY_REQUEST, com.alfred.app.net.HistoryRequest(since = midnight)))
        }
        pendingDeletes.toList().forEach { d ->
            if (socket.send(Envelope.of(MsgType.PLAN_DELETE, com.alfred.app.net.PlanDomain(d)))) pendingDeletes -= d
        }
        // la posizione va al server a ogni connessione (meteo del briefing), anche se il concierge usa una città scelta
        if (settingsRepo.settings.first().shareLocation) scope.launch { refreshLocation() }
        socket.send(Envelope.of(MsgType.BRIEFING_CONFIG, briefingConfig(settingsRepo.settings.first())))
        for (d in listOf(Domain.NUTRITION, Domain.TRAINING)) {
            if (stored.active[d] == null && stored.proposals[d] == null) requestPlan(d)
        }
        if (_cards.value.isEmpty()) requestConcierge()
        requestShopping()
        requestTrips()
        requestPantry()
        requestStudy()
        requestProjects()
        requestResearches()
        requestBusinessPlans()
        requestThreads()
        if (pendingHealthClear &&
            socket.send(Envelope.of(MsgType.HEALTH_SYNC, com.alfred.app.net.HealthSyncPayload(clear = true)))) {
            pendingHealthClear = false
        }
        syncHealth(force = true)
        if (pendingContactsClear &&
            socket.send(Envelope.of(MsgType.CONTACTS_SYNC, com.alfred.app.net.ContactsSync(clear = true)))) {
            pendingContactsClear = false
        }
        syncContacts()
        scope.launch { sendDeviceSettings(settingsRepo.settings.first().dndMeetings) }
    }

    private fun setStatus(id: String, status: MsgStatus) = _messages.update { list ->
        list.map { if (it.id == id && it.status.ordinal < status.ordinal) it.copy(status = status) else it }
    }

    /** Il server annuncia una versione nuova dell'app (lo collega AppContainer all'AppUpdater). */
    var onAppUpdate: (() -> Unit)? = null

    private suspend fun handle(env: Envelope) {
        when (env.type) {
            MsgType.APP_UPDATE -> onAppUpdate?.invoke()
            MsgType.CHAT_REPLY -> env.decodePayload<ChatPayload>()?.let { p ->
                _typing.value = null
                p.replyTo?.let { setStatus(it, MsgStatus.DELIVERED) }
                _messages.update {
                    // già arrivato dall'altra strada (cronologia ripresa all'apertura): stesso id, niente doppione
                    if (it.any { m -> m.id == env.id }) it
                    else it + ChatMessage(env.id, p.text, fromMe = false, ts = env.ts, agent = p.agent,
                        suggestion = p.suggestion, link = p.link, rateable = p.rateable)
                }
                if (p.replyTo != null && voiceIds.remove(p.replyTo)) _voiceReplies.emit(p.speak?.takeIf { it.isNotBlank() } ?: p.text)
                // briefing arrivato dal socket con l'app in background e senza push FCM: notifica locale
                if (p.notify && !p.pushed) {
                    val visible = androidx.lifecycle.ProcessLifecycleOwner.get().lifecycle.currentState
                        .isAtLeast(androidx.lifecycle.Lifecycle.State.STARTED)
                    if (!visible) Notifications.push(appContext, p.agent?.replaceFirstChar { it.uppercase() } ?: "Alfred",
                        p.text, "chat")
                }
            }

            MsgType.CHAT_TYPING -> env.decodePayload<TypingPayload>()?.let {
                _typing.value = if (it.typing) (it.agent ?: "Alfred") else null
            }

            MsgType.CHAT_ACK -> env.decodePayload<AckPayload>()?.let { setStatus(it.id, MsgStatus.DELIVERED) }

            MsgType.PLAN_DATA -> env.decodePayload<WeekPlan>()?.let { receivePlan(it) }

            MsgType.PLAN_EMPTY -> env.decodePayload<com.alfred.app.net.PlanEmpty>()?.let { e ->
                _loading.update { it - e.domain }
            }

            MsgType.CONCIERGE_CARDS -> env.decodePayload<ConciergeCards>()?.let {
                _cards.value = it.cards
                it.city?.let { c -> _conciergeCity.value = c }
                _loading.update { s -> s - Domain.CONCIERGE }
            }

            // la proposta può arrivare anche da una richiesta fatta in chat o a voce: la conferma resta nell'app
            MsgType.CONCIERGE_PROPOSAL -> env.decodePayload<com.alfred.app.net.BookingProposal>()?.let {
                _booking.value = BookingFlow.Proposed(it)
            }

            MsgType.CONCIERGE_BOOKING_RESULT -> env.decodePayload<com.alfred.app.net.BookingResultPayload>()?.let {
                _booking.value = if (it.status == "cancelled") null else BookingFlow.Done(it)
            }

            // eventi in calendario ed email: anche se chiesti a voce, la conferma resta un tocco nell'app
            MsgType.ACTION_PROPOSAL -> env.decodePayload<com.alfred.app.net.ActionProposal>()?.let {
                enqueueAction(it)
                val visible = androidx.lifecycle.ProcessLifecycleOwner.get().lifecycle.currentState
                    .isAtLeast(androidx.lifecycle.Lifecycle.State.STARTED)
                if (!visible) Notifications.push(appContext, it.title, it.summary + " — apri Alfred per confermare", "chat")
            }

            MsgType.DEVICE_COMMAND -> env.decodePayload<com.alfred.app.net.DeviceCommand>()?.let {
                answerDeviceCommand(it)
            }

            MsgType.CONTACTS_LOOKUP -> env.decodePayload<com.alfred.app.net.ContactsLookup>()?.let {
                answerContactsLookup(it)
            }

            MsgType.ACTION_RESULT -> env.decodePayload<com.alfred.app.net.ActionResult>()?.let {
                onActionResult(it)
            }

            MsgType.STUDY_DATA -> env.decodePayload<com.alfred.app.net.StudyData>()?.let { _study.value = it }
            MsgType.STUDY_SESSION -> env.decodePayload<com.alfred.app.net.StudySession>()?.let {
                _studyReport.value = null
                _studySession.value = it
            }
            MsgType.STUDY_REPORT -> env.decodePayload<com.alfred.app.net.StudyReport>()?.let { _studyReport.value = it }
            MsgType.STUDY_PDF -> env.decodePayload<com.alfred.app.net.StudyPdf>()?.let { p ->
                _studyPdfs.update { l -> (l.filterNot { it.pathId == p.pathId && it.kind == p.kind } + p).takeLast(3) }
            }
            MsgType.CHAT_FEEDBACK_RESULT -> env.decodePayload<com.alfred.app.net.ChatFeedbackResult>()?.let { r ->
                // il server conferma il giudizio (anche quello dato da un altro telefono) oppure lo rifiuta
                if (pendingRatings[r.id] == r.rating || !r.ok) pendingRatings.remove(r.id)
                else if (pendingRatings.containsKey(r.id)) return@let   // conferma di un tocco precedente: vale l'ultimo
                _messages.update { list ->
                    list.map { m ->
                        if (m.id != r.id) m
                        else if (r.ok) m.copy(rating = r.rating, rateable = true)
                        else m.copy(rating = 0, rateable = false)
                    }
                }
                if (!r.ok) _errors.emit("Questa risposta non si può valutare")
            }
            MsgType.CHAT_CLEARED -> { _messages.value = emptyList(); _hasOlder.value = false }
            MsgType.CHAT_HISTORY -> env.decodePayload<com.alfred.app.net.ChatHistory>()?.let { h ->
                _hasOlder.value = h.hasMore
                _messages.update { current ->
                    // solo se nel frattempo non è arrivato altro (messaggi nuovi restano in fondo, senza doppioni)
                    val known = current.map { it.id }.toSet()
                    val restored = h.messages.filter { it.id !in known }.map {
                        ChatMessage(it.id, it.text, fromMe = it.fromMe, ts = it.ts, agent = it.agent,
                            status = MsgStatus.SENT, rateable = it.rateable, rating = it.rating)
                    }
                    // giudizi dati da un altro telefono o prima di riaprire l'app
                    val fromServer = h.messages.associateBy { it.id }
                    restored + current.map { m ->
                        fromServer[m.id]?.let { s ->
                            m.copy(rateable = s.rateable, rating = pendingRatings[m.id] ?: s.rating)
                        } ?: m
                    }
                }
            }
            MsgType.REPORTS_DATA -> env.decodePayload<com.alfred.app.net.ReportsData>()?.let { _reports.value = it }
            MsgType.REPORT_CARD -> env.decodePayload<com.alfred.app.net.MonthlyReport>()?.let { r ->
                _messages.update {
                    if (it.any { m -> m.id == env.id }) it
                    else it + ChatMessage(env.id, r.title, fromMe = false, ts = env.ts, agent = "Resoconto", report = r)
                }
                requestReports()
            }
            MsgType.RECIPES_DATA -> env.decodePayload<com.alfred.app.net.RecipesData>()?.let { _recipes.value = it }
            MsgType.RECIPE_CARD -> env.decodePayload<com.alfred.app.net.RecipeData>()?.let { r ->
                _messages.update {
                    it + ChatMessage(env.id, r.title, fromMe = false, ts = env.ts, agent = "Ricetta", recipe = r)
                }
            }
            MsgType.BODY_DATA -> env.decodePayload<com.alfred.app.net.BodyData>()?.let { _body.value = it }
            MsgType.USAGE_DATA -> env.decodePayload<com.alfred.app.net.UsageData>()?.let { _usage.value = it }
            MsgType.AUTONOMY_DATA -> env.decodePayload<com.alfred.app.net.AutonomyData>()?.let { _autonomy.value = it }
            MsgType.GOALS_DATA -> env.decodePayload<com.alfred.app.net.GoalsData>()?.let { _goals.value = it }
            MsgType.AUTONOMY_DONE -> env.decodePayload<com.alfred.app.net.AutonomyDone>()?.let { d ->
                _autoDone.update { l -> (l.filterNot { it.logId == d.logId } + d).takeLast(5) }
            }
            MsgType.AUTONOMY_RESULT -> env.decodePayload<com.alfred.app.net.AutonomyResult>()?.let {
                _autonomyNote.value = it.message
            }
            MsgType.CAD_PROGRESS -> env.decodePayload<com.alfred.app.net.CadProgress>()?.let { c ->
                _cadBuild.value = c
                if (c.stage == "done") requestProjects()
            }
            MsgType.BODYSCAN_RESULT -> env.decodePayload<com.alfred.app.net.BodyScanResult>()?.let { r ->
                bodyScanTimeout?.cancel()
                _bodyScan.value = BodyScanState.Done(r)
                _bodyScans.update { listOf(r.scan) + it.filter { s -> s.id != r.scan.id } }
                requestBody()                                   // peso aggiornato nel profilo
            }
            MsgType.BODYSCAN_DATA -> env.decodePayload<com.alfred.app.net.BodyScanData>()?.let { _bodyScans.value = it.scans }
            MsgType.RESEARCH_LIST -> env.decodePayload<com.alfred.app.net.ResearchList>()?.let {
                _researches.value = it.researches
            }
            MsgType.RESEARCH_ITEM -> env.decodePayload<com.alfred.app.net.ResearchItem>()?.let { upsertResearch(it) }
            MsgType.RESEARCH_CARD -> env.decodePayload<com.alfred.app.net.ResearchItem>()?.let { r ->
                upsertResearch(r)
                _messages.update {
                    if (it.any { m -> m.id == env.id }) it
                    else it + ChatMessage(env.id, r.title ?: r.question, fromMe = false, ts = env.ts,
                        agent = "Ricerca", research = r)
                }
            }
            MsgType.INCOME_DATA -> env.decodePayload<com.alfred.app.net.IncomeData>()?.let { _income.value = it }
            MsgType.LEADS_LIST -> env.decodePayload<com.alfred.app.net.LeadList>()?.let { _leads.value = it.leads }
            MsgType.THREADS_LIST -> env.decodePayload<com.alfred.app.net.ThreadList>()?.let { _threads.value = it.threads }
            MsgType.BUSINESS_LIST -> env.decodePayload<com.alfred.app.net.BusinessList>()?.let { l ->
                _businessPlans.value = l.plans
                _openBusiness.value?.let { o -> l.plans.firstOrNull { it.id == o.id }?.let { n ->
                    _openBusiness.value = n.copy(markdown = o.markdown) } }
            }
            MsgType.BUSINESS_ITEM -> env.decodePayload<com.alfred.app.net.BusinessPlan>()?.let { b ->
                if (wantedBusiness == b.id) _openBusiness.value = b
            }
            MsgType.BUSINESS_CARD -> env.decodePayload<com.alfred.app.net.BusinessPlan>()?.let { b ->
                _messages.update {
                    if (it.any { m -> m.id == env.id }) it
                    else it + ChatMessage(env.id, b.title, fromMe = false, ts = env.ts, agent = "Business", business = b)
                }
            }
            MsgType.PROJECTS_DATA -> env.decodePayload<com.alfred.app.net.ProjectsData>()?.let { _projects.value = it }
            MsgType.DOCUMENTS_DATA -> env.decodePayload<com.alfred.app.net.DocumentsData>()?.let { _documents.value = it }
            // a app aperta la notifica FCM non compare: lo diciamo con lo snackbar (mai in chat)
            MsgType.DOCUMENTS_REMINDER -> env.decodePayload<com.alfred.app.net.DocumentReminder>()?.let {
                _errors.tryEmit("🪪 ${it.title}")
                requestDocuments()
            }

            MsgType.PLAN_DELETED -> env.decodePayload<com.alfred.app.net.PlanDomain>()?.let { removePlanLocally(it.domain) }

            MsgType.DEVICE_REGISTERED -> {
                val serverPush = (env.payload as? kotlinx.serialization.json.JsonObject)?.get("push")?.toString() != "false"
                com.alfred.app.push.PushManager.status.value =
                    if (serverPush) "✓ Telefono registrato sul server: le notifiche arrivano anche ad app chiusa"
                    else "Telefono registrato, ma sul server manca FIREBASE_SERVICE_ACCOUNT"
            }

            MsgType.PANTRY_DATA -> env.decodePayload<com.alfred.app.net.PantryData>()?.let { _pantry.value = it.items }

            MsgType.PRODUCT_DATA -> env.decodePayload<com.alfred.app.net.ProductData>()?.let { p ->
                val cur = _product.value
                if (cur is ProductState.Loading && cur.requestId == p.requestId) _product.value = ProductState.Ready(p, cur.expiry)
            }

            MsgType.TRIP_DATA -> env.decodePayload<com.alfred.app.net.TripData>()?.let { d ->
                _trips.value = d.trips
                _loading.update { it - Domain.TRIP }
            }

            MsgType.SHOPPING_DATA -> env.decodePayload<com.alfred.app.net.ShoppingData>()?.let { d ->
                _shopping.value = d.items
                _loading.update { it - Domain.SHOPPING }
            }

            MsgType.GOOGLE_STATUS -> env.decodePayload<com.alfred.app.net.GoogleStatus>()?.let { _google.value = it }

            MsgType.RECIPE_DATA -> env.decodePayload<com.alfred.app.net.RecipeData>()?.let { r ->
                r.requestId?.let { id -> pendingRecipeKeys.remove(id)?.let { recipeCache[it] = r } }
                val cur = _recipe.value
                if (cur is RecipeState.Loading && cur.requestId == r.requestId) _recipe.value = RecipeState.Ready(r)
            }

            MsgType.EXERCISE_DATA -> env.decodePayload<com.alfred.app.net.ExerciseData>()?.let { x ->
                x.requestId?.let { id -> pendingExerciseKeys.remove(id)?.let { exerciseCache[it] = x } }
                val cur = _exercise.value
                if (cur is ExerciseState.Loading && cur.requestId == x.requestId) _exercise.value = ExerciseState.Ready(x)
            }

            MsgType.GOOGLE_AUTH_URL -> env.decodePayload<com.alfred.app.net.GoogleAuthUrl>()?.let {
                _googleAuthUrls.emit(it.url)
            }

            MsgType.FOOD_RESULT -> env.decodePayload<FoodResult>()?.let { r ->
                foodLookups[r.requestId]?.let { it.complete(r); return@let }
                val current = _food.value
                if (current is FoodAnalysis.Analyzing && current.requestId == r.requestId) {
                    foodTimeout?.cancel()
                    _food.value = if (r.items.isEmpty()) FoodAnalysis.Failed(r.notes ?: "Non ho riconosciuto cibo nella foto")
                                  else FoodAnalysis.Done(r)
                }
            }

            MsgType.ERROR -> env.decodePayload<ErrorPayload>()?.let { e ->
                if (e.domain == Domain.CONCIERGE && _booking.value != null && _booking.value !is BookingFlow.Done) {
                    _booking.value = BookingFlow.Failed(e.message)
                    return@let
                }
                if (e.domain == "exercise") {
                    (_exercise.value as? ExerciseState.Loading)?.let { _exercise.value = ExerciseState.Failed(it.title, e.message) }
                    return@let
                }
                if (e.domain == "bodyscan" && _bodyScan.value == BodyScanState.Running) {
                    bodyScanTimeout?.cancel()
                    _bodyScan.value = BodyScanState.Failed(e.message)
                    return@let
                }
                if (e.domain == "recipe") {
                    (_recipe.value as? RecipeState.Loading)?.let { _recipe.value = RecipeState.Failed(it.title, e.message) }
                    return@let
                }
                if (e.domain == Domain.FOOD && _food.value is FoodAnalysis.Analyzing) {
                    foodTimeout?.cancel()
                    _food.value = FoodAnalysis.Failed(e.message)
                }
                e.domain?.let { d -> _loading.update { it - d } }
                _typing.value = null
                _errors.emit(e.message)
            }

            MsgType.PING -> socket.send(Envelope(type = MsgType.PONG))
        }
    }
}

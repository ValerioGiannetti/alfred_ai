package com.alfred.app.net

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.encodeToJsonElement
import java.util.UUID

/**
 * Protocollo JSON su WebSocket. Ogni frame è un Envelope:
 *   { "type": "...", "id": "uuid", "ts": 1732700000000, "payload": { ... } }
 * Vedi README.md per la specifica completa.
 */
val AlfredJson = Json {
    ignoreUnknownKeys = true
    encodeDefaults = true
    explicitNulls = false
    isLenient = true
    coerceInputValues = true
}

object MsgType {
    // client -> server
    const val CHAT_MESSAGE = "chat.message"
    const val PLAN_REQUEST = "plan.request"
    const val PLAN_CONFIRM = "plan.confirm"
    const val CONCIERGE_REQUEST = "concierge.request"
    const val DEVICE_REGISTER = "device.register"
    const val PLAN_PROGRESS = "plan.progress"
    const val FOOD_ANALYZE = "food.analyze"
    const val MEAL_LOG = "meal.log"
    const val MEAL_ADD = "meal.add"
    const val BODY_REQUEST = "body.request"
    const val BODY_UPDATE = "body.update"
    const val BODY_DATA = "body.data"
    const val CHAT_HISTORY_REQUEST = "chat.history.request"
    const val CHAT_HISTORY = "chat.history"
    const val CHAT_CLEAR = "chat.clear"
    const val CHAT_CLEARED = "chat.cleared"
    const val RECIPES_REQUEST = "recipes.request"
    const val RECIPES_UPDATE = "recipes.update"
    const val RECIPES_DATA = "recipes.data"
    const val RECIPE_CARD = "recipe.card"
    const val REPORTS_REQUEST = "reports.request"
    const val REPORT_GENERATE = "report.generate"
    const val REPORTS_DATA = "reports.data"
    const val REPORT_CARD = "report.card"
    const val WORKOUT_SESSION = "workout.session"
    const val CONCIERGE_BOOK = "concierge.book"
    const val CONCIERGE_BOOK_CONFIRM = "concierge.book.confirm"
    const val CONCIERGE_BOOK_CANCEL = "concierge.book.cancel"
    const val PONG = "pong"
    const val ACTION_CONFIRM = "action.confirm"
    const val ACTION_CANCEL = "action.cancel"
    const val GOOGLE_CONNECT = "google.connect"
    const val GOOGLE_DISCONNECT = "google.disconnect"
    const val GOOGLE_STATUS_REQUEST = "google.status.request"
    const val BRIEFING_CONFIG = "briefing.config"
    const val RECIPE_REQUEST = "recipe.request"
    const val EXERCISE_REQUEST = "exercise.request"
    const val DEVICE_LOCATION = "device.location"
    const val SHOPPING_REQUEST = "shopping.request"
    const val SHOPPING_UPDATE = "shopping.update"
    const val TRIP_REQUEST = "trip.request"
    const val PANTRY_REQUEST = "pantry.request"
    const val PLAN_DELETE = "plan.delete"
    const val STUDY_REQUEST = "study.request"
    const val DOCUMENTS_REQUEST = "documents.request"
    const val DOCUMENTS_UPDATE = "documents.update"
    const val STUDY_UPDATE = "study.update"
    const val PROJECTS_REQUEST = "projects.request"
    const val PROJECTS_UPDATE = "projects.update"
    const val HEALTH_SYNC = "health.sync"
    const val PANTRY_UPDATE = "pantry.update"
    const val PRODUCT_LOOKUP = "product.lookup"
    const val TRIP_UPDATE = "trip.update"

    // server -> client
    const val CHAT_REPLY = "chat.reply"
    const val PROACTIVE_FEEDBACK = "proactive.feedback"
    const val CHAT_FEEDBACK = "chat.feedback"
    const val CHAT_FEEDBACK_RESULT = "chat.feedback.result"
    const val RESEARCH_REQUEST = "research.request"
    const val RESEARCH_GET = "research.get"
    const val RESEARCH_UPDATE = "research.update"
    const val RESEARCH_LIST = "research.list"
    const val RESEARCH_ITEM = "research.item"
    const val RESEARCH_CARD = "research.card"
    const val CHAT_TYPING = "chat.typing"
    const val CHAT_ACK = "chat.ack"
    const val PLAN_DATA = "plan.data"
    const val CONCIERGE_CARDS = "concierge.cards"
    const val FOOD_RESULT = "food.result"
    const val WORKOUT_RESULT = "workout.result"
    const val CONCIERGE_PROPOSAL = "concierge.booking.proposal"
    const val CONCIERGE_BOOKING_RESULT = "concierge.booking.result"
    const val ERROR = "error"
    const val ACTION_PROPOSAL = "action.proposal"
    const val ACTION_RESULT = "action.result"
    const val GOOGLE_AUTH_URL = "google.auth_url"
    const val GOOGLE_STATUS = "google.status"
    const val RECIPE_DATA = "recipe.data"
    const val EXERCISE_DATA = "exercise.data"
    const val PLAN_EMPTY = "plan.empty"
    const val SHOPPING_DATA = "shopping.data"
    const val TRIP_DATA = "trip.data"
    const val PANTRY_DATA = "pantry.data"
    const val DEVICE_REGISTERED = "device.registered"
    const val PLAN_DELETED = "plan.deleted"
    const val STUDY_DATA = "study.data"
    const val PROJECTS_DATA = "projects.data"
    const val DOCUMENTS_DATA = "documents.data"
    const val DOCUMENTS_REMINDER = "documents.reminder"
    const val PRODUCT_DATA = "product.data"
    const val PING = "ping"
}

object Domain {
    const val NUTRITION = "nutrition"
    const val TRAINING = "training"
    const val CONCIERGE = "concierge"
    const val FOOD = "food"
    const val SHOPPING = "shopping"
    const val TRIP = "trip"
    const val PANTRY = "pantry"

    fun label(domain: String) = when (domain) {
        NUTRITION -> "Nutrizionista"
        TRAINING -> "Personal Trainer"
        CONCIERGE -> "Concierge"
        else -> domain
    }
}

@Serializable
data class Envelope(
    val type: String,
    val id: String = UUID.randomUUID().toString(),
    val ts: Long = System.currentTimeMillis(),
    val payload: JsonElement = JsonObject(emptyMap()),
) {
    companion object {
        inline fun <reified T> of(type: String, payload: T, id: String = UUID.randomUUID().toString()) =
            Envelope(type = type, id = id, payload = AlfredJson.encodeToJsonElement(payload))
    }
}

inline fun <reified T> Envelope.decodePayload(): T? =
    runCatching { AlfredJson.decodeFromJsonElement<T>(payload) }.getOrNull()

// ---------- Chat ----------

@Serializable
data class ChatPayload(
    val text: String,
    /** "text" | "voice" */
    val source: String = "text",
    /** Agent che risponde (es. "nutrizionista"), opzionale. */
    val agent: String? = null,
    /** Id del messaggio utente a cui si risponde. */
    val replyTo: String? = null,
    /** Il server ha la traccia di questa risposta: si può valutare con 👍/👎. */
    val rateable: Boolean = false,
    /** Messaggio spontaneo (briefing) da notificare se l'app non è in primo piano. */
    val notify: Boolean = false,
    /** true = il server l'ha già notificato con FCM: niente notifica doppia. */
    val pushed: Boolean = false,
    /** Proposta spontanea di Alfred con il pulsante "sì" (null = messaggio normale). */
    val suggestion: Suggestion? = null,
)

/** Server → client: proposta di Alfred. Se accettata, l'app invia [accept] come messaggio dell'utente. */
@Serializable
data class Suggestion(
    val id: String,
    val rule: String = "",
    val accept: String,
    val acceptLabel: String = "Sì, fallo",
)

/** Client → server: risposta alla proposta (i "no" ripetuti mettono in pausa quel tipo di proposta). */
@Serializable
data class ProactiveFeedback(val id: String, val accepted: Boolean)

@Serializable
data class AckPayload(val id: String)

@Serializable
data class TypingPayload(val typing: Boolean, val agent: String? = null)

// ---------- Piani (nutrizionista / personal trainer) ----------

@Serializable
data class PlanRequest(val domain: String, val regenerate: Boolean = false)

@Serializable
data class PlanItem(
    /** "HH:mm": se presente, genera un promemoria settimanale. */
    val time: String? = null,
    val title: String,
    val detail: String? = null,
    /** Badge breve: "520 kcal", "4x10", "30 min"... */
    val tag: String? = null,
    /** false per non creare il promemoria di questa voce. */
    val notify: Boolean = true,
    /** Calorie previste (pasti) o stimate bruciate (esercizi). Se manca si prova a leggerle da `tag`. */
    val kcal: Int? = null,
    /** Allenamento: tipo per il coach con fotocamera ("squat", "push_up", "bicep_curl", "lunge",
     *  "shoulder_press", "lateral_raise", "deadlift", "plank"). Se manca si deduce dal titolo. */
    val exercise: String? = null,
    val sets: Int? = null,
    val reps: Int? = null,
    /** Esercizi isometrici (plank): secondi per serie. */
    val holdSec: Int? = null,
    val restSec: Int? = null,
) {
    /** kcal esplicite oppure estratte da un tag tipo "520 kcal". */
    fun kcalOrParsed(): Int? = kcal ?: tag?.let { KCAL_REGEX.find(it)?.groupValues?.get(1)?.toIntOrNull() }
}

private val KCAL_REGEX = Regex("""(\d{2,4})\s*kcal""", RegexOption.IGNORE_CASE)

@Serializable
data class DayPlan(
    /** "MON".."SUN" oppure "lunedì".."domenica" (riconosciuti entrambi). */
    val day: String,
    val title: String? = null,
    val summary: String? = null,
    val items: List<PlanItem> = emptyList(),
)

@Serializable
data class WeekPlan(
    /** "nutrition" | "training" */
    val domain: String,
    /** Id univoco del piano: serve per conferma/rifiuto. Se manca l'app ne calcola uno dal contenuto. */
    val id: String? = null,
    /** "proposed" (default: va confermato) | "active" (già confermato, es. da un altro dispositivo). */
    val status: String = "proposed",
    val title: String? = null,
    /** Primo giorno del programma (yyyy-MM-dd): prima di questa data niente promemoria né spunte. */
    val startDate: String? = null,
    val generatedAt: Long? = null,
    val notes: String? = null,
    val days: List<DayPlan> = emptyList(),
) {
    fun startLocalDate(): java.time.LocalDate? = startDate?.let { runCatching { java.time.LocalDate.parse(it) }.getOrNull() }

    /** true se il programma è già in vigore in quella data. */
    fun startedBy(date: java.time.LocalDate): Boolean = startLocalDate()?.let { !date.isBefore(it) } ?: true
}

/** Un promemoria generato dal piano confermato (inviato anche al server). */
@Serializable
data class ReminderSpec(
    val key: String,
    val domain: String,
    /** Indice della voce nel giorno (per il "✓ Fatto" dalla notifica). */
    val itemIndex: Int = -1,
    /** 1 = lunedì … 7 = domenica */
    val weekday: Int,
    /** "HH:mm" dell'attività (il promemoria scatta leadMinutes prima). */
    val time: String,
    val title: String,
    val body: String? = null,
    /** Niente promemoria prima del primo giorno del programma (yyyy-MM-dd). */
    val startDate: String? = null,
    /** true = controllo "Hai mangiato?" un'ora dopo il pasto (solo se non è già segnato). */
    val check: Boolean = false,
)

@Serializable
data class PlanConfirm(
    val domain: String,
    val planId: String,
    val accepted: Boolean,
    /** true: i promemoria li programma il telefono → il server non deve duplicarli via FCM. */
    val localReminders: Boolean = true,
    val leadMinutes: Int = 0,
    val reminders: List<ReminderSpec> = emptyList(),
    val timezone: String = java.util.TimeZone.getDefault().id,
)

// ---------- Concierge ----------

object ConciergeType {
    const val HOTEL = "hotel"
    const val RESTAURANT = "restaurant"
    const val EVENT = "event"
    const val EXPERIENCE = "experience"
    const val OTHER = "other"
}

@Serializable
data class ConciergeRequest(
    /** null = tutti i tipi */
    val type: String? = null,
    /** Città (default lato server: Roma). */
    val city: String? = null,
    /** Ricerca libera: "sushi", "spa", "jazz"… */
    val query: String? = null,
    /** Posizione del telefono: la ricerca parte da qui invece che dal centro città. */
    val lat: Double? = null,
    val lng: Double? = null,
)

@Serializable
data class ConciergeCard(
    val id: String,
    /** "hotel" | "restaurant" | "event" | "experience" | "other" */
    val type: String = ConciergeType.OTHER,
    val title: String,
    val subtitle: String? = null,
    val description: String? = null,
    val imageUrl: String? = null,
    /** Sottocategoria libera ("Spa", "Concerto", "Sushi"...). */
    val category: String? = null,
    /** 0..5 (stelle hotel o valutazione ristorante). */
    val rating: Float? = null,
    /** "€", "€€", "€€€" oppure "da 120 €/notte". */
    val price: String? = null,
    /** Ristoranti: tipo di cucina. */
    val cuisine: String? = null,
    val address: String? = null,
    val lat: Double? = null,
    val lng: Double? = null,
    val phone: String? = null,
    /** Eventi: inizio/fine in epoch millis. */
    val startsAt: Long? = null,
    val endsAt: Long? = null,
    /** Eventi: luogo. */
    val venue: String? = null,
    val tags: List<String> = emptyList(),
    val actionLabel: String? = null,
    val actionUrl: String? = null,
    /** Fonte dei dati da mostrare (es. "Dati: Google · Foto: Mario"). */
    val attribution: String? = null,
    /** true se il concierge può prenotarla (anche solo aprendo la pagina ufficiale). */
    val bookable: Boolean = false,
)

@Serializable
data class ConciergeCards(val cards: List<ConciergeCard> = emptyList(), val city: String? = null)

// ---------- Prenotazioni del concierge (sempre con consenso esplicito) ----------

/** Client → server: chiede una PROPOSTA di prenotazione (non prenota ancora nulla). */
@Serializable
data class BookRequest(
    val cardId: String,
    val date: String? = null,        // yyyy-MM-dd
    val time: String? = null,        // HH:mm
    val partySize: Int = 2,
    val checkIn: String? = null,
    val checkOut: String? = null,
    val notes: String? = null,
)

/** Server → client: cosa verrà fatto. Si esegue solo dopo BookConfirm con consent = true. */
@Serializable
data class BookingProposal(
    val proposalId: String,
    val cardId: String? = null,
    val title: String? = null,
    val cardType: String? = null,
    /** "instant" = prenotazione diretta, "request" = richiesta al locale, "handoff" = pagina ufficiale. */
    val mode: String = "handoff",
    val summary: String,
    val priceText: String? = null,
    val cancellation: String? = null,
    val expiresAt: Long? = null,
    val requiresConsent: Boolean = true,
)

@Serializable
data class BookConfirm(val proposalId: String, val consent: Boolean)

@Serializable
data class BookCancel(val proposalId: String)

@Serializable
data class BookingResultPayload(
    val proposalId: String,
    val cardId: String? = null,
    /** "confirmed" | "pending" | "handoff" | "failed" | "cancelled" */
    val status: String,
    val message: String,
    val reference: String? = null,
    val url: String? = null,
)

// ---------- Avanzamento (check) ----------

/** Client → server: una voce del piano segnata come fatta / non fatta. */
@Serializable
data class PlanProgress(
    val domain: String,
    val planId: String,
    /** "yyyy-MM-dd" */
    val date: String,
    val itemIndex: Int,
    val title: String,
    val done: Boolean,
    val doneCount: Int,
    val total: Int,
    val ts: Long = System.currentTimeMillis(),
)

// ---------- Foto del cibo ----------

/** Client → server: foto del piatto da analizzare (l'id dell'envelope è il requestId). */
@Serializable
data class FoodAnalyze(
    /** JPEG in base64 (lato lungo ≤ 1024 px, < 400 KB). Null se il pasto è descritto a parole ([text]). */
    val image: String? = null,
    /** Pasto descritto a parole ("una tazza di latte e cereali"): inserimento manuale senza foto. */
    val text: String? = null,
    val mime: String = "image/jpeg",
    /** Pasto del piano a cui probabilmente corrisponde (aiuta l'agent). */
    val mealHint: String? = null,
    val plannedKcal: Int? = null,
    /** Cibi riconosciuti dallo scanner sul telefono (ML Kit), in ordine di confidenza. */
    val detected: List<DetectedLabel> = emptyList(),
    val locale: String = "it-IT",
)

@Serializable
data class DetectedLabel(val name: String, val confidence: Float)

@Serializable
data class FoodItem(
    val name: String,
    val grams: Int? = null,
    val kcal: Int = 0,
    val protein: Float? = null,
    val carbs: Float? = null,
    val fat: Float? = null,
    /** 0..1 */
    val confidence: Float? = null,
)

/** Server → client. */
@Serializable
data class FoodResult(
    val requestId: String,
    val items: List<FoodItem> = emptyList(),
    val totalKcal: Int? = null,
    val notes: String? = null,
) {
    fun total(): Int = totalKcal ?: items.sumOf { it.kcal }
}

/** Client → server: pasto registrato (da foto o manuale). */
@Serializable
data class MealLogPayload(
    val id: String,
    val date: String,
    val title: String,
    val kcal: Int,
    val protein: Float? = null,
    val carbs: Float? = null,
    val fat: Float? = null,
    val items: List<FoodItem> = emptyList(),
    /** Indice del pasto del piano a cui è collegato, null = extra. */
    val plannedItemIndex: Int? = null,
    val ts: Long = System.currentTimeMillis(),
)

// ---------- Allenamento con il coach (fotocamera) ----------

@Serializable
data class WorkoutSetPayload(
    val setIndex: Int,
    val reps: Int,
    val targetReps: Int? = null,
    /** Ripetizioni incomplete (non contate). */
    val partialReps: Int = 0,
    val holdSec: Int? = null,
    val durationSec: Int,
    /** Secondi medi per ripetizione. */
    val avgRepSec: Float? = null,
    /** Angolo estremo medio raggiunto (gradi): indica l'ampiezza del movimento. */
    val avgPeakAngle: Float? = null,
    /** codice errore → ripetizioni in cui si è verificato (es. "torso": 3). */
    val faults: Map<String, Int> = emptyMap(),
)

/** Client → server: sessione di un esercizio fatta con il coach. */
@Serializable
data class WorkoutSession(
    val sessionId: String,
    val planId: String? = null,
    val date: String,
    val itemIndex: Int? = null,
    val title: String,
    val detail: String? = null,
    val exercise: String,
    val startedAt: Long,
    val endedAt: Long,
    /** Durata totale, pause tra le serie comprese. */
    val durationSec: Int,
    val weightKg: Float? = null,
    val sets: List<WorkoutSetPayload> = emptyList(),
    val source: String = "camera",
)

/** Server → client. */
@Serializable
data class WorkoutResult(
    val sessionId: String,
    val kcal: Int,
    /** kcal oltre il metabolismo a riposo, se il server le calcola. */
    val netKcal: Int? = null,
    val met: Float? = null,
    val activity: String? = null,
    /** Commento del personal trainer sull'esecuzione. */
    val feedback: String? = null,
    val notes: String? = null,
)

// ---------- Azioni con consenso (Agenda, Comunicazioni) ----------

/** Server → client: un agent propone un'azione (evento, email). Si esegue solo dopo ActionConfirm. */
@Serializable
data class ActionProposal(
    val proposalId: String,
    /** "calendar.create" | "calendar.update" | "calendar.delete" | "email.send" */
    val kind: String,
    val title: String,
    val summary: String,
    val details: List<String> = emptyList(),
    val agent: String? = null,
    val expiresAt: Long? = null,
    val requiresConsent: Boolean = true,
)

@Serializable
data class ActionConfirm(val proposalId: String, val consent: Boolean)

@Serializable
data class ActionCancel(val proposalId: String)

/** Server → client. status: "done" | "failed" | "cancelled" */
@Serializable
data class ActionResult(val proposalId: String, val status: String, val message: String, val url: String? = null)

/** Client → server: dove si trova il telefono (per il concierge e il contesto degli agent). */
@Serializable
data class DeviceLocation(val lat: Double, val lng: Double, val city: String? = null, val ts: Long)

/** Server → client: per quel dominio non c'è nessun programma (fine del caricamento). */
@Serializable
data class PlanEmpty(val domain: String)

// ---------- Ricette dei pasti ----------

/** Client → server: "come si fa?" per un pasto del programma (ingredienti e grammature dal piano). */
@Serializable
data class RecipeRequest(val title: String, val detail: String? = null, val kcal: Int? = null)

@Serializable
data class RecipeIngredient(val name: String, val quantity: String)

@Serializable
data class RecipeData(
    val requestId: String? = null,
    val title: String,
    val servings: Int = 1,
    val minutes: Int? = null,
    val ingredients: List<RecipeIngredient> = emptyList(),
    val steps: List<String> = emptyList(),
    val tips: List<String> = emptyList(),
    // ---- ricettario (null/false per la ricetta "al volo" di un pasto del programma) ----
    /** Id nel ricettario di famiglia. */
    val id: Long? = null,
    val kcal: Int? = null,
    val tags: List<String> = emptyList(),
    val saved: Boolean = false,
    val savedBy: String? = null,
    /** cuoco | programma */
    val source: String? = null,
)

/** Ricettario di famiglia: salvate con ⭐ e proposte in chat negli ultimi [recentDays] giorni. */
@Serializable
data class RecipesData(
    val saved: List<RecipeData> = emptyList(),
    val recent: List<RecipeData> = emptyList(),
    val recentDays: Int = 7,
)

/** Client → server. op: save | unsave | delete | to_shopping (id) · add (recipe, entra già salvata). */
@Serializable
data class RecipesUpdate(val op: String, val id: Long? = null, val recipe: RecipeData? = null)

// ---------- Account Google e briefing ----------

@Serializable
data class GoogleStatus(
    /** false = il server non ha le credenziali Google configurate. */
    val configured: Boolean = false,
    val connected: Boolean = false,
    val email: String? = null,
    val calendar: Boolean = false,
    val gmail: Boolean = false,
)

@Serializable
data class GoogleAuthUrl(val url: String)

@Serializable
data class BriefingSlot(val enabled: Boolean, val time: String)

@Serializable
data class BriefingConfig(
    val morning: BriefingSlot,
    val evening: BriefingSlot,
    /** Interruttore "Suggerimenti di Alfred". */
    val proactive: Boolean = true,
)

// ---------- Dispositivo / push ----------

@Serializable
data class DeviceRegister(
    val fcmToken: String,
    val platform: String = "android",
    val appVersion: String? = null,
    val timezone: String = java.util.TimeZone.getDefault().id,
)

@Serializable
data class ErrorPayload(val message: String, val code: String? = null, val domain: String? = null)

// ---------- Lista della spesa (condivisa dalla famiglia) ----------

@Serializable
data class ShoppingItem(
    val id: Long,
    val name: String,
    val qty: Double? = null,
    val unit: String? = null,
    val label: String = "",
    val category: String = "Altro",
    val checked: Boolean = false,
    val source: String? = null,
)

/** Server → client: la lista intera, inviata a tutti i telefoni della famiglia a ogni modifica. */
@Serializable
data class ShoppingData(val items: List<ShoppingItem> = emptyList())

/** Client → server. op: add | check | uncheck | remove | clear_checked | from_plan */
@Serializable
data class ShoppingUpdate(
    val op: String,
    val id: Long? = null,
    val name: String? = null,
    val qty: Double? = null,
    val unit: String? = null,
    val days: Int? = null,
)

// ---------- Viaggi (condivisi dalla famiglia) ----------

@Serializable
data class TripItem(
    val id: Long,
    val day: String,              // yyyy-MM-dd
    val time: String? = null,     // HH:mm
    val title: String,
    val kind: String = "attività", // trasporto | alloggio | attività | cibo | altro
    val place: String? = null,
    val notes: String? = null,
    @SerialName("booking_ref") val bookingRef: String? = null,
    val link: String? = null,       // https: prenotazione del volo, sito del museo…
)

@Serializable
data class TripCheck(val id: Long, val text: String, val category: String = "Bagaglio", val checked: Boolean = false)

@Serializable
data class Trip(
    val id: Long,
    val title: String,
    val destination: String,
    @SerialName("start_date") val startDate: String,
    @SerialName("end_date") val endDate: String,
    val nights: Int = 0,
    val travelers: List<String> = emptyList(),
    val style: List<String> = emptyList(),
    val abroad: Boolean = false,
    val transport: String? = null,
    val lodging: String? = null,
    val notes: String? = null,
    val items: List<TripItem> = emptyList(),
    val checklist: List<TripCheck> = emptyList(),
    /** Documenti (dalla sezione Documenti) che scadono prima del rientro: calcolato dal server, senza modelli. */
    val docWarnings: List<String> = emptyList(),
)

/** Server → client: i viaggi in programma della famiglia, a ogni modifica. */
@Serializable
data class TripData(val trips: List<Trip> = emptyList())

/** Client → server. op: check | uncheck | add_check | remove_check | remove_item | cancel_trip */
@Serializable
data class TripUpdate(
    val op: String,
    val tripId: Long,
    val id: Long? = null,
    val text: String? = null,
    val category: String? = null,
)

// ---------- Spiegazione degli esercizi ----------

/** Client → server: "come si fa?" per un esercizio del programma. */
@Serializable
data class ExerciseRequest(val title: String, val detail: String? = null)

@Serializable
data class ExerciseData(
    val requestId: String? = null,
    val title: String,
    val muscles: List<String> = emptyList(),
    val equipment: List<String> = emptyList(),
    val setup: List<String> = emptyList(),
    val steps: List<String> = emptyList(),
    val breathing: String? = null,
    val mistakes: List<String> = emptyList(),
    val easier: String? = null,
    val harder: String? = null,
    val safety: List<String> = emptyList(),
)

// ---------- Dispensa e codici a barre ----------

@Serializable
data class PantryItem(
    val id: Long,
    val name: String,
    val qty: Double? = null,
    val unit: String? = null,
    val label: String = "",
    val expires: String? = null,       // yyyy-MM-dd
    val estimated: Boolean = false,    // true = scadenza stimata dal tipo di alimento, da verificare
    val barcode: String? = null,
    val category: String = "Altro",
)

@Serializable
data class PantryData(val items: List<PantryItem> = emptyList())

/** Client → server. op: add | set_expiry | set_qty | consume | remove */
@Serializable
data class PantryUpdate(
    val op: String,
    val id: Long? = null,
    val name: String? = null,
    val qty: Double? = null,
    val unit: String? = null,
    val expires: String? = null,
    val barcode: String? = null,
)

@Serializable
data class ProductLookup(val barcode: String)

/** Server → client: prodotto dal codice a barre (Open Food Facts o nome già dato dalla famiglia). */
@Serializable
data class ProductData(
    val requestId: String? = null,
    val barcode: String = "",
    val found: Boolean = false,
    val source: String = "none",
    val name: String? = null,
    val brand: String? = null,
    val qty: Double? = null,
    val unit: String? = null,
    val label: String = "",
    val category: String? = null,
    @SerialName("expires_estimate") val expiresEstimate: String? = null,
    val error: String? = null,
)

/** Elimina il programma di un dominio (client → server) / è stato eliminato (server → client, anche da chat). */
@Serializable
data class PlanDomain(val domain: String)

// ---------- Studio (Tutor) ----------

@Serializable
data class StudyTopic(val idx: Int, val title: String, val status: String = "todo", val notes: String? = null)

@Serializable
data class StudyPath(
    val id: Long,
    val subject: String,
    val goal: String? = null,
    val level: String? = null,
    val learner: String? = null,
    @SerialName("minutes_per_day") val minutesPerDay: Int? = null,
    val topics: List<StudyTopic> = emptyList(),
    val cards: Int = 0,
    @SerialName("cards_known") val cardsKnown: Int = 0,
    val due: Int = 0,
    @SerialName("next_review") val nextReview: String? = null,
    /** Tutte le schede del percorso (per vederle ed eliminarle). */
    @SerialName("card_list") val cardList: List<StudyCardItem> = emptyList(),
)

@Serializable
data class StudyCardItem(val id: Long, val front: String, val back: String, val box: Int = 1, val due: String? = null)

@Serializable
data class StudyCard(
    val id: Long,
    @SerialName("path_id") val pathId: Long,
    val subject: String = "",
    val front: String,
    val back: String,
    val box: Int = 1,
)

@Serializable
data class StudyData(val paths: List<StudyPath> = emptyList(), val due: List<StudyCard> = emptyList())

/**
 * Client → server. op: review (cardId, correct, finished) | topic (pathId, idx, status) | archive (pathId)
 * | delete (pathId) | topic_delete (pathId, idx) | card_delete (cardId). Le eliminazioni sono definitive.
 */
@Serializable
data class StudyUpdate(
    val op: String,
    val cardId: Long? = null,
    val correct: Boolean? = null,
    val finished: Boolean? = null,
    val pathId: Long? = null,
    val idx: Int? = null,
    val status: String? = null,
)

// ---------- documenti personali: solo app ↔ server, mai verso i modelli ----------

@Serializable
data class PersonalDocument(
    val id: Long? = null,
    val kind: String = "passaporto",
    val holder: String = "",
    val number: String? = null,
    val notes: String? = null,
    val issued: String? = null,
    val expires: String? = null,
    val shared: Boolean = false,
    val mine: Boolean = true,
    val owner: String = "",
    val daysLeft: Int? = null,
    val leadDays: Int = 30,
    /** ok | soon | expired | none */
    val status: String = "none",
    val advice: String = "",
)

@Serializable
data class DocumentsData(
    val documents: List<PersonalDocument> = emptyList(),
    val kinds: List<String> = emptyList(),
    /** false = sul server manca ALFRED_SECRET_KEY: numero e note non vengono salvati. */
    val secretsEnabled: Boolean = true,
)

/** Client → server. op: save (doc) | delete (id). */
@Serializable
data class DocumentsUpdate(val op: String, val doc: PersonalDocument? = null, val id: Long? = null)

@Serializable
data class DocumentReminder(val id: Long, val title: String, val text: String)

/** Server → client: pasto registrato dalla chat ("stamattina latte e cereali"): l'app lo salva nel diario. */
@Serializable
data class MealAdd(
    val title: String,
    val items: List<FoodItem> = emptyList(),
    val kcal: Int = 0,
    val date: String,
    /** Titolo del pasto del programma a cui corrisponde (viene spuntato). */
    val plannedTitle: String? = null,
)

// ---------- peso, altezza e BMI (calcolato dal server, fasce OMS per adulti) ----------

@Serializable
data class WeightPoint(val date: String, val weightKg: Float)

@Serializable
data class BodyData(
    val weightKg: Float? = null,
    val heightCm: Int? = null,
    val age: Int? = null,
    val bmi: Float? = null,
    /** "normopeso", "sovrappeso"…; null se mancano i dati o per i minorenni. */
    val category: String? = null,
    /** under | normal | over | obese */
    val band: String? = null,
    val healthyMinKg: Float? = null,
    val healthyMaxKg: Float? = null,
    val note: String = "",
    val history: List<WeightPoint> = emptyList(),
    /** M | F */
    val sex: String? = null,
    /** sedentario | leggero | moderato | intenso | molto_intenso */
    val activityLevel: String? = null,
    /** dimagrimento | mantenimento | ipertrofia */
    val goal: String? = null,
    /** Fabbisogno giornaliero (stessa formula del nutrizionista); null senza peso o per i minorenni. */
    val need: KcalNeed? = null,
    /** Dati che mancano per un calcolo preciso ("altezza", "età"…). */
    val needMissing: List<String> = emptyList(),
)

@Serializable
data class KcalNeed(
    val bmr: Int,
    val tdee: Int,
    val goal: String,
    val targetKcal: Int,
    val proteinG: Int,
    val carbsG: Int,
    val fatG: Int,
    val method: String = "",
    val notes: List<String> = emptyList(),
)

@Serializable
data class BodyUpdate(
    val weightKg: Float? = null,
    val heightCm: Int? = null,
    val age: Int? = null,
    val sex: String? = null,
    val activityLevel: String? = null,
    val goal: String? = null,
)

/** Server → client: gli ultimi messaggi della conversazione (per ritrovare la chat dopo aver chiuso l'app). */
@Serializable
data class ChatHistory(
    val messages: List<HistoryMessage> = emptyList(),
    /** Ci sono messaggi più vecchi di quelli mandati ("Mostra messaggi precedenti"). */
    val hasMore: Boolean = false,
)

/** Client → server: [since] = solo da quell'istante (all'apertura: da mezzanotte), [before] = più vecchi di. */
@Serializable
data class HistoryRequest(val since: Long? = null, val before: Long? = null, val limit: Int = 40)

@Serializable
data class HistoryMessage(
    val id: String,
    val fromMe: Boolean,
    val text: String,
    val agent: String? = null,
    /** 0 = orario sconosciuto (messaggi salvati prima che il server li datasse). */
    val ts: Long = 0,
    /** Risposta con traccia sul server: si può dare 👍/👎. */
    val rateable: Boolean = false,
    /** Giudizio già dato: 1, -1 o 0. */
    val rating: Int = 0,
)

// ---------- resoconto mensile (nutrizionista, personal trainer, tutor) ----------

@Serializable
data class ReportStat(val label: String, val value: String)

@Serializable
data class ReportSection(
    val agent: String,
    val label: String,
    val emoji: String = "",
    val text: String,
    /** Numeri principali calcolati dal server (non dal modello). */
    val stats: List<ReportStat> = emptyList(),
)

@Serializable
data class MonthlyReport(
    /** "2026-11" */
    val month: String,
    val title: String,
    val created: Long = 0,
    val sections: List<ReportSection> = emptyList(),
)

@Serializable
data class ReportsData(val reports: List<MonthlyReport> = emptyList())

/** Client → server: prepara (o rifà) il resoconto; null = il mese scorso. */
@Serializable
data class ReportGenerate(val month: String? = null)

// ---------- Officina: progetti da costruire (componenti, passi, codice e schemi) ----------

@Serializable
data class ProjectPart(
    val id: Long,
    val name: String,
    val qty: Int = 1,
    val price: Double? = null,
    val url: String? = null,
    val notes: String? = null,
    /** "da comprare" | "ordinato" | "preso" */
    val status: String = "da comprare",
)

@Serializable
data class ProjectStep(val idx: Int, val title: String, val detail: String? = null, val done: Boolean = false)

@Serializable
data class ProjectNote(
    val id: Long,
    /** codice | schema | nota | fonte */
    val kind: String,
    val title: String,
    val body: String,
    val lang: String? = null,
    val updated: Long = 0,
    /** Percorso del file nella cartella del progetto sul server, es. "firmware/src/main.cpp". */
    val filename: String? = null,
)

@Serializable
data class Project(
    val id: Long,
    val title: String,
    val goal: String? = null,
    /** active | paused | done */
    val status: String = "active",
    val cost: Double = 0.0,
    val toBuy: Double = 0.0,
    val nextStep: String? = null,
    val parts: List<ProjectPart> = emptyList(),
    val steps: List<ProjectStep> = emptyList(),
    val notes: List<ProjectNote> = emptyList(),
    /** Disegni: schema a blocchi, collegamenti, viste quotate. */
    val drawings: List<ProjectDrawing> = emptyList(),
    /** Cartella del progetto sul server, relativa a "progetti/" (null se il server non scrive i file). */
    val folder: String? = null,
)

/** Disegno del progetto, generato dal server in SVG. */
@Serializable
data class ProjectDrawing(
    val id: Long,
    /** collegamenti | blocchi | vista | prodotto */
    val kind: String,
    val title: String,
    val svg: String,
    val updated: Long = 0,
    /** Percorso nella cartella del progetto, es. "disegni/collegamenti.svg". */
    val file: String? = null,
)

@Serializable
data class ProjectsData(val projects: List<Project> = emptyList())

/**
 * Client → server. op: step (projectId, idx, done) | part (projectId, partId, status) | status (projectId, status)
 * | delete (projectId) | part_delete / step_delete / note_delete / drawing_delete (projectId, itemId).
 */
@Serializable
data class ProjectUpdate(
    val op: String,
    val projectId: Long,
    val idx: Int? = null,
    val done: Boolean? = null,
    val partId: Long? = null,
    val status: String? = null,
    val itemId: Long? = null,
)

// ---------- salute: riepiloghi giornalieri da Health Connect ----------

@Serializable
data class HealthDay(
    val date: String,
    val steps: Long? = null,
    val activeKcal: Long? = null,
    val restingHr: Long? = null,
    val avgHr: Long? = null,
    val minHr: Long? = null,
    val maxHr: Long? = null,
    val sleepMin: Int? = null,
    val sleepStart: String? = null,
    val sleepEnd: String? = null,
    val sources: List<String> = emptyList(),
) {
    fun hasData() = listOf(steps, activeKcal, restingHr, avgHr, sleepMin).any { it != null }
}

/** days = riepiloghi; clear = true quando l'utente smette di condividere (il server cancella tutto). */
@Serializable
data class HealthSyncPayload(val days: List<HealthDay> = emptyList(), val clear: Boolean = false)

/** 👍 (1) / 👎 (-1) / tolto (0) su una risposta: alimenta i dati per addestrare gli esperti (backend traces.py). */
@Serializable
data class ChatFeedback(val id: String, val rating: Int, val comment: String? = null)

/** Esito del giudizio: ok = false → il server non ha la traccia di quella risposta (non valutabile). */
@Serializable
data class ChatFeedbackResult(val id: String, val rating: Int = 0, val ok: Boolean = false)

// ---------- ricerche approfondite (backend research.py) ----------

@Serializable
data class ResearchSource(val n: Int, val url: String, val title: String? = null, val kind: String = "web")

@Serializable
data class ResearchItem(
    val id: Long,
    val question: String,
    val depth: String = "normale",
    /** queued | running | done | failed */
    val status: String,
    /** fase in corso, es. "leggo 12 fonti" */
    val phase: String? = null,
    val title: String? = null,
    val summary: String? = null,
    val error: String? = null,
    /** percorso del file sul server, se salvata (es. "progetti/fam_valerio/ricerche/2026-12-05-pompe.md") */
    val filePath: String? = null,
    val created: Long = 0,
    val finished: Long? = null,
    /** numero di fonti citate */
    val sources: Int = 0,
    /** ricerca anche nel deep web: banche dati (OpenAlex, arXiv, PubMed, leggi) e siti esplorati */
    val deepWeb: Boolean = false,
    /** solo con research.get: il rapporto in markdown e le fonti */
    val report: String? = null,
    val sourceList: List<ResearchSource> = emptyList(),
)

@Serializable
data class ResearchList(val researches: List<ResearchItem> = emptyList())

@Serializable
data class ResearchRef(val id: Long, val op: String? = null)

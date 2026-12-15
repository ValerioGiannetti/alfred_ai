package com.alfred.app.data

import android.content.Context
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.floatPreferencesKey
import androidx.datastore.preferences.core.intPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import com.alfred.app.net.AlfredJson
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map
import kotlinx.serialization.Serializable

private val Context.dataStore by preferencesDataStore(name = "alfred_settings")

/**
 * Impronta vocale dell'utente, due parti:
 *  - phrase*: x-vector medio su FRASI LUNGHE lette in registrazione (indipendente dal testo,
 *    affidabile): usato per verificare i comandi.
 *  - centroid: x-vector medio su pronunce di "Alfred" (dipendente dal testo, enunciato corto):
 *    usato per il controllo veloce sulla wake word.
 */
@Serializable
data class VoiceProfile(
    val centroid: List<Float>,
    val samples: Int,
    /** Soglia calibrata per "Alfred" (similarità coseno minima). */
    val calibratedThreshold: Float,
    val phraseCentroid: List<Float>? = null,
    val phraseSamples: Int = 0,
    /** Soglia calibrata per i comandi/frasi. */
    val phraseThreshold: Float = 0.6f,
    /** Secondi totali di voce usati per l'impronta delle frasi. */
    val phraseSeconds: Float = 0f,
    /** Comandi brevi di verifica usati per tarare la soglia dei comandi. */
    val verifySamples: Int = 0,
    /** "good" | "fair" | "poor" | "unknown": qualità della registrazione. */
    val quality: String = "unknown",
    val createdAt: Long = System.currentTimeMillis(),
    /** Quante volte l'impronta dei comandi si è adattata a comandi veri accettati. */
    val adaptations: Int = 0,
)

data class AppSettings(
    val serverUrl: String = DEFAULT_URL,
    val authToken: String = "",
    val alwaysListening: Boolean = false,
    /** Confidenza minima Vosk (0..1) per accettare la parola "Alfred". */
    val wakeThreshold: Float = 0.85f,
    /** Legge ad alta voce le risposte ai comandi vocali. */
    val ttsEnabled: Boolean = true,
    /** Accetta wake word e comandi solo dalla voce registrata. */
    val speakerVerification: Boolean = false,
    /** Similarità coseno minima con l'impronta "Alfred" (0..1). */
    val speakerThreshold: Float = 0.55f,
    /** Similarità coseno minima con l'impronta delle frasi, per i comandi (0..1). */
    val commandSpeakerThreshold: Float = 0.6f,
    val voiceProfile: VoiceProfile? = null,
    /** Promemoria locali per i piani confermati. */
    val remindersEnabled: Boolean = true,
    /** "Hai mangiato?" un'ora dopo i pasti del piano non ancora segnati. */
    val mealCheck: Boolean = true,
    /** Avviso quando i pasti registrati superano l'obiettivo di kcal del giorno. */
    val kcalAlert: Boolean = true,
    /** Proposte spontanee di Alfred (allenamento saltato, cibi in scadenza, orari…). */
    val proactive: Boolean = true,
    /** Riepiloghi da Health Connect (passi, battito, sonno) inviati ad Alfred. Spento di default. */
    val shareHealth: Boolean = false,
    /** Rubrica per Alfred: ricerca di un contatto su richiesta e compleanni (contacts/PhoneContacts.kt). */
    val shareContacts: Boolean = false,
    /** «Silenzioso durante gli impegni» (device/DndControl.kt): il server manda le finestre dell'agenda. */
    val dndMeetings: Boolean = false,
    /** Minuti di anticipo del promemoria rispetto all'orario dell'attività. */
    val reminderLeadMinutes: Int = 10,
    /** Peso corporeo (kg) per il calcolo delle calorie bruciate. */
    val bodyWeightKg: Float? = null,
    /** Città del concierge (usata quando la posizione è spenta o non disponibile). */
    val conciergeCity: String = "Roma",
    /** Il concierge cerca dove ti trovi (posizione del telefono). */
    val conciergeUseLocation: Boolean = true,
    /** Invia la posizione (zona, ~100 m) al server: meteo del briefing e "qui vicino". Indipendente dal concierge. */
    val shareLocation: Boolean = true,
    /** Il permesso della posizione è già stato chiesto una volta all'avvio. */
    val locationAsked: Boolean = false,
    /** Come Alfred ti chiama nel saluto ("Ciao Marco, come posso aiutarti?"). */
    val userName: String = "",
    /** Saluto a voce quando dici "Alfred" (false = solo beep). */
    val greetingEnabled: Boolean = true,
    /** Come Alfred ti chiama a voce: "signore", "signora" oppure "nome" (per i ragazzi di casa). */
    val addressAs: String = "signore",
    /** Conversazione continua: dopo la risposta a voce resta in ascolto qualche secondo, senza ridire "Alfred". */
    val followUp: Boolean = true,
    /** Interrompere Alfred mentre parla dicendo «Alfred» o «stop» (voice/AlfredListenerService, barge-in). */
    val bargeIn: Boolean = true,
    /** Comandi vocali trascritti sul server (Whisper di Groq): molto più precisi di Vosk; senza rete resta Vosk. */
    val cloudStt: Boolean = true,
    /** Voce naturale generata dal server (Google Chirp 3 HD); senza rete o senza server, la voce di Android. */
    val cloudTts: Boolean = true,
    /** Voce del server scelta (es. "it-IT-Chirp3-HD-Charon"); null = quella predefinita del server. */
    val cloudVoice: String? = null,
    /** Voce del TTS (nome tecnico); null = predefinita del sistema. */
    val ttsVoice: String? = null,
    val ttsRate: Float = 1.0f,
    val ttsPitch: Float = 1.0f,
    /** Briefing del mattino e della sera (orari "HH:mm", nel fuso orario del telefono). */
    val briefingMorning: Boolean = true,
    val briefingMorningTime: String = "07:30",
    val briefingEvening: Boolean = true,
    val briefingEveningTime: String = "21:00",
    /** Aggiornamento automatico dell'app quando esce una versione nuova (docs/AGGIORNAMENTI.md). */
    val autoUpdate: Boolean = true,
) {
    /** La verifica è attiva solo se c'è davvero un'impronta registrata. */
    val verifyActive: Boolean get() = speakerVerification && voiceProfile != null

    companion object {
        const val DEFAULT_URL = "wss://alfred.tuodominio.it/ws/agent"
    }
}

class SettingsRepository(private val context: Context) {

    private object Keys {
        val URL = stringPreferencesKey("server_url")
        val TOKEN = stringPreferencesKey("auth_token")
        val LISTEN = booleanPreferencesKey("always_listening")
        val THRESHOLD = floatPreferencesKey("wake_threshold")
        val TTS = booleanPreferencesKey("tts_enabled")
        val SPK_ON = booleanPreferencesKey("speaker_verification")
        val SPK_THRESHOLD = floatPreferencesKey("speaker_threshold")
        val SPK_CMD_THRESHOLD = floatPreferencesKey("speaker_cmd_threshold")
        val SPK_PROFILE = stringPreferencesKey("voice_profile")
        val REMINDERS = booleanPreferencesKey("reminders_enabled")
        val REMINDER_LEAD = intPreferencesKey("reminder_lead_minutes")
        val MEAL_CHECK = booleanPreferencesKey("meal_check")
        val KCAL_ALERT = booleanPreferencesKey("kcal_alert")
        val PROACTIVE = booleanPreferencesKey("proactive")
        val SHARE_HEALTH = booleanPreferencesKey("share_health")
        val SHARE_CONTACTS = booleanPreferencesKey("share_contacts")
        val DND_MEETINGS = booleanPreferencesKey("dnd_meetings")
        val WEIGHT = floatPreferencesKey("body_weight_kg")
        val CITY = stringPreferencesKey("concierge_city")
        val USE_LOCATION = booleanPreferencesKey("concierge_use_location")
        val SHARE_LOCATION = booleanPreferencesKey("share_location")
        val LOCATION_ASKED = booleanPreferencesKey("location_asked")
        val NAME = stringPreferencesKey("user_name")
        val GREETING = booleanPreferencesKey("greeting_enabled")
        val ADDRESS_AS = stringPreferencesKey("address_as")
        val FOLLOW_UP = booleanPreferencesKey("voice_follow_up")
        val BARGE_IN = booleanPreferencesKey("voice_barge_in")
        val VOICE = stringPreferencesKey("tts_voice")
        val RATE = floatPreferencesKey("tts_rate")
        val PITCH = floatPreferencesKey("tts_pitch")
        val BRIEF_AM = booleanPreferencesKey("briefing_morning")
        val BRIEF_AM_TIME = stringPreferencesKey("briefing_morning_time")
        val BRIEF_PM = booleanPreferencesKey("briefing_evening")
        val BRIEF_PM_TIME = stringPreferencesKey("briefing_evening_time")
        val AUTO_UPDATE = booleanPreferencesKey("auto_update")
        val CLOUD_STT = booleanPreferencesKey("cloud_stt")
        val CLOUD_TTS = booleanPreferencesKey("cloud_tts")
        val CLOUD_VOICE = stringPreferencesKey("cloud_voice")
    }

    val settings: Flow<AppSettings> = context.dataStore.data.map { p: Preferences ->
        AppSettings(
            serverUrl = p[Keys.URL] ?: AppSettings.DEFAULT_URL,
            authToken = p[Keys.TOKEN] ?: "",
            alwaysListening = p[Keys.LISTEN] ?: false,
            wakeThreshold = p[Keys.THRESHOLD] ?: 0.85f,
            ttsEnabled = p[Keys.TTS] ?: true,
            speakerVerification = p[Keys.SPK_ON] ?: false,
            voiceProfile = p[Keys.SPK_PROFILE]?.let {
                runCatching { AlfredJson.decodeFromString(VoiceProfile.serializer(), it) }.getOrNull()
            },
            // Soglie tarate con la vecchia regola (media − 2σ, fino a 0,85): troppo alte, respingevano il
            // proprietario. Se sono ancora quelle della taratura (non cambiate a mano) valgono i nuovi tetti.
            speakerThreshold = capIfCalibrated(p[Keys.SPK_THRESHOLD] ?: 0.55f, p[Keys.SPK_PROFILE],
                { it.calibratedThreshold }, com.alfred.app.voice.SpeakerVerifier.WAKE_MAX),
            commandSpeakerThreshold = capIfCalibrated(p[Keys.SPK_CMD_THRESHOLD] ?: 0.6f, p[Keys.SPK_PROFILE],
                { it.phraseThreshold }, com.alfred.app.voice.SpeakerVerifier.CMD_MAX),
            remindersEnabled = p[Keys.REMINDERS] ?: true,
            reminderLeadMinutes = p[Keys.REMINDER_LEAD] ?: 10,
            mealCheck = p[Keys.MEAL_CHECK] ?: true,
            kcalAlert = p[Keys.KCAL_ALERT] ?: true,
            proactive = p[Keys.PROACTIVE] ?: true,
            shareHealth = p[Keys.SHARE_HEALTH] ?: false,
            shareContacts = p[Keys.SHARE_CONTACTS] ?: false,
            dndMeetings = p[Keys.DND_MEETINGS] ?: false,
            bodyWeightKg = p[Keys.WEIGHT],
            conciergeCity = p[Keys.CITY] ?: "Roma",
            conciergeUseLocation = p[Keys.USE_LOCATION] ?: true,
            shareLocation = p[Keys.SHARE_LOCATION] ?: true,
            locationAsked = p[Keys.LOCATION_ASKED] ?: false,
            userName = p[Keys.NAME] ?: "",
            greetingEnabled = p[Keys.GREETING] ?: true,
            addressAs = p[Keys.ADDRESS_AS] ?: "signore",
            followUp = p[Keys.FOLLOW_UP] ?: true,
            bargeIn = p[Keys.BARGE_IN] ?: true,
            cloudStt = p[Keys.CLOUD_STT] ?: true,
            cloudTts = p[Keys.CLOUD_TTS] ?: true,
            cloudVoice = p[Keys.CLOUD_VOICE],
            ttsVoice = p[Keys.VOICE],
            ttsRate = p[Keys.RATE] ?: 1.0f,
            ttsPitch = p[Keys.PITCH] ?: 1.0f,
            briefingMorning = p[Keys.BRIEF_AM] ?: true,
            briefingMorningTime = p[Keys.BRIEF_AM_TIME] ?: "07:30",
            briefingEvening = p[Keys.BRIEF_PM] ?: true,
            briefingEveningTime = p[Keys.BRIEF_PM_TIME] ?: "21:00",
            autoUpdate = p[Keys.AUTO_UPDATE] ?: true,
        )
    }

    suspend fun setServer(url: String, token: String) = context.dataStore.edit {
        it[Keys.URL] = url.trim()
        it[Keys.TOKEN] = token.trim()
    }

    suspend fun setAlwaysListening(enabled: Boolean) =
        context.dataStore.edit { it[Keys.LISTEN] = enabled }

    suspend fun setWakeThreshold(value: Float) =
        context.dataStore.edit { it[Keys.THRESHOLD] = value.coerceIn(0.3f, 0.99f) }

    suspend fun setTtsEnabled(enabled: Boolean) =
        context.dataStore.edit { it[Keys.TTS] = enabled }

    suspend fun setSpeakerVerification(enabled: Boolean) =
        context.dataStore.edit { it[Keys.SPK_ON] = enabled }

    suspend fun setSpeakerThreshold(value: Float) =
        context.dataStore.edit { it[Keys.SPK_THRESHOLD] = value.coerceIn(0.2f, 0.95f) }

    suspend fun setCommandSpeakerThreshold(value: Float) =
        context.dataStore.edit { it[Keys.SPK_CMD_THRESHOLD] = value.coerceIn(0.2f, 0.95f) }

    /** Salva l'impronta, applica le soglie calibrate e attiva la verifica. */
    /** Solo l'impronta (adattamento ai comandi veri): le soglie, anche se cambiate a mano, restano. */
    suspend fun updateVoiceProfile(profile: VoiceProfile) = context.dataStore.edit {
        it[Keys.SPK_PROFILE] = AlfredJson.encodeToString(VoiceProfile.serializer(), profile)
    }

    private fun capIfCalibrated(stored: Float, profileJson: String?, calibrated: (VoiceProfile) -> Float, cap: Float): Float {
        val profile = profileJson?.let { runCatching { AlfredJson.decodeFromString(VoiceProfile.serializer(), it) }.getOrNull() }
            ?: return stored
        return if (kotlin.math.abs(stored - calibrated(profile)) < 0.001f && stored > cap) cap else stored
    }

    suspend fun saveVoiceProfile(profile: VoiceProfile) = context.dataStore.edit {
        it[Keys.SPK_PROFILE] = AlfredJson.encodeToString(VoiceProfile.serializer(), profile)
        it[Keys.SPK_THRESHOLD] = profile.calibratedThreshold
        it[Keys.SPK_CMD_THRESHOLD] = profile.phraseThreshold
        it[Keys.SPK_ON] = true
    }

    suspend fun setReminders(enabled: Boolean, leadMinutes: Int) = context.dataStore.edit {
        it[Keys.REMINDERS] = enabled
        it[Keys.REMINDER_LEAD] = leadMinutes.coerceIn(0, 120)
    }

    suspend fun setMealCheck(enabled: Boolean) = context.dataStore.edit { it[Keys.MEAL_CHECK] = enabled }
    suspend fun setKcalAlert(enabled: Boolean) = context.dataStore.edit { it[Keys.KCAL_ALERT] = enabled }
    suspend fun setProactive(enabled: Boolean) = context.dataStore.edit { it[Keys.PROACTIVE] = enabled }
    suspend fun setShareHealth(enabled: Boolean) = context.dataStore.edit { it[Keys.SHARE_HEALTH] = enabled }
    suspend fun setShareContacts(enabled: Boolean) = context.dataStore.edit { it[Keys.SHARE_CONTACTS] = enabled }
    suspend fun setDndMeetings(enabled: Boolean) = context.dataStore.edit { it[Keys.DND_MEETINGS] = enabled }

    suspend fun setBodyWeight(kg: Float?) = context.dataStore.edit {
        if (kg == null) it.remove(Keys.WEIGHT) else it[Keys.WEIGHT] = kg.coerceIn(30f, 250f)
    }

    suspend fun setConciergeCity(city: String) = context.dataStore.edit {
        it[Keys.CITY] = city.trim().ifBlank { "Roma" }
    }

    suspend fun setConciergeUseLocation(on: Boolean) = context.dataStore.edit { it[Keys.USE_LOCATION] = on }
    suspend fun setShareLocation(on: Boolean) = context.dataStore.edit { it[Keys.SHARE_LOCATION] = on }
    suspend fun setLocationAsked() = context.dataStore.edit { it[Keys.LOCATION_ASKED] = true }

    suspend fun setUserName(name: String) = context.dataStore.edit { it[Keys.NAME] = name.trim().take(30) }

    suspend fun setGreeting(enabled: Boolean) = context.dataStore.edit { it[Keys.GREETING] = enabled }
    suspend fun setAddressAs(value: String) = context.dataStore.edit { it[Keys.ADDRESS_AS] = value }
    suspend fun setFollowUp(enabled: Boolean) = context.dataStore.edit { it[Keys.FOLLOW_UP] = enabled }
    suspend fun setBargeIn(enabled: Boolean) = context.dataStore.edit { it[Keys.BARGE_IN] = enabled }

    suspend fun setCloudStt(enabled: Boolean) = context.dataStore.edit { it[Keys.CLOUD_STT] = enabled }

    suspend fun setCloudTts(enabled: Boolean, voice: String?) = context.dataStore.edit {
        it[Keys.CLOUD_TTS] = enabled
        if (voice == null) it.remove(Keys.CLOUD_VOICE) else it[Keys.CLOUD_VOICE] = voice
    }

    suspend fun setAutoUpdate(enabled: Boolean) = context.dataStore.edit { it[Keys.AUTO_UPDATE] = enabled }

    suspend fun setBriefing(morning: Boolean, morningTime: String, evening: Boolean, eveningTime: String) =
        context.dataStore.edit {
            it[Keys.BRIEF_AM] = morning
            it[Keys.BRIEF_AM_TIME] = morningTime
            it[Keys.BRIEF_PM] = evening
            it[Keys.BRIEF_PM_TIME] = eveningTime
        }

    suspend fun setTtsVoice(voice: String?, rate: Float, pitch: Float) = context.dataStore.edit {
        if (voice == null) it.remove(Keys.VOICE) else it[Keys.VOICE] = voice
        it[Keys.RATE] = rate.coerceIn(0.5f, 2.0f)
        it[Keys.PITCH] = pitch.coerceIn(0.5f, 2.0f)
    }

    suspend fun clearVoiceProfile() = context.dataStore.edit {
        it.remove(Keys.SPK_PROFILE)
        it[Keys.SPK_ON] = false
    }
}

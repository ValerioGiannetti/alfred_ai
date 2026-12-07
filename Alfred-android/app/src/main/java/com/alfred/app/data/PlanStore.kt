package com.alfred.app.data

import android.content.Context
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import com.alfred.app.net.AlfredJson
import com.alfred.app.net.WeekPlan
import kotlinx.coroutines.flow.first
import kotlinx.serialization.Serializable

private val Context.planStore by preferencesDataStore(name = "alfred_plans")

/** Piani persistiti: servono offline e per riprogrammare i promemoria dopo un riavvio. */
@Serializable
data class StoredPlans(
    val active: Map<String, WeekPlan> = emptyMap(),
    val proposals: Map<String, WeekPlan> = emptyMap(),
    /** Id dei piani rifiutati (per non riproporli a ogni connessione). */
    val rejected: List<String> = emptyList(),
    /** Token FCM noto (registrato sul server a ogni connessione). */
    val fcmToken: String? = null,
)

class PlanStore(private val context: Context) {
    private val key = stringPreferencesKey("plans_json")

    suspend fun load(): StoredPlans =
        context.planStore.data.first()[key]
            ?.let { runCatching { AlfredJson.decodeFromString(StoredPlans.serializer(), it) }.getOrNull() }
            ?: StoredPlans()

    suspend fun save(plans: StoredPlans) {
        context.planStore.edit { it[key] = AlfredJson.encodeToString(StoredPlans.serializer(), plans) }
    }

    suspend fun update(block: (StoredPlans) -> StoredPlans): StoredPlans {
        val next = block(load())
        save(next)
        return next
    }
}

/** Id stabile del piano: quello del server oppure un hash del contenuto. */
fun WeekPlan.key(): String =
    id ?: ("h" + AlfredJson.encodeToString(WeekPlan.serializer(), copy(status = "proposed")).hashCode().toUInt())

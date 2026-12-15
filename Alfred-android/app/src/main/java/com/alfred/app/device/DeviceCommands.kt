package com.alfred.app.device

import android.content.Context
import android.util.Log
import com.alfred.app.AlfredApp
import com.alfred.app.net.AlfredJson
import com.alfred.app.ui.components.ModelFiles
import kotlinx.coroutines.flow.first
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.addJsonObject
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.util.concurrent.TimeUnit

/** Esito di un comando, rimandato al server (device.result). */
@Serializable
data class DeviceResult(val reqId: String, val ok: Boolean, val message: String = "", val data: JsonElement? = null)

/**
 * I comandi che il server manda al telefono (backend device_control.py), via WebSocket o via notifica dati
 * Firebase quando l'app è chiusa: alarm.set, timer.set, alarm.list, alarm.cancel, dnd.set, dnd.plan.
 */
object DeviceCommands {
    private const val TAG = "DeviceCommands"
    private val http = OkHttpClient.Builder().connectTimeout(10, TimeUnit.SECONDS).readTimeout(15, TimeUnit.SECONDS)
        .build()

    private fun JsonObject.str(k: String) = (this[k] as? JsonPrimitive)?.contentOrNull?.takeIf { it.isNotBlank() }

    fun handle(ctx: Context, reqId: String, cmd: String, args: JsonObject): DeviceResult = try {
        when (cmd) {
            "alarm.set" -> {
                val spec = AlarmSpec(
                    id = args.str("id") ?: reqId.take(10), kind = "alarm", time = args.str("time"),
                    date = args.str("date"),
                    days = (args["days"] as? JsonArray)?.mapNotNull { it.jsonPrimitive.intOrNull } ?: emptyList(),
                    label = args.str("label") ?: "",
                )
                AlfredAlarms.add(ctx, spec)?.let { DeviceResult(reqId, true, it) }
                    ?: DeviceResult(reqId, false, "quell'orario è già passato")
            }
            "timer.set" -> {
                val secs = (args["seconds"] as? JsonPrimitive)?.intOrNull ?: 0
                if (secs <= 0) DeviceResult(reqId, false, "durata non valida")
                else DeviceResult(reqId, true, AlfredAlarms.add(ctx, AlarmSpec(
                    id = args.str("id") ?: reqId.take(10), kind = "timer", label = args.str("label") ?: "",
                    at = System.currentTimeMillis() + secs * 1000L,
                )) ?: "")
            }
            "alarm.list" -> DeviceResult(reqId, true, data = buildJsonObject {
                putJsonArray("items") {
                    AlfredAlarms.all(ctx).sortedBy { it.at }.forEach { s ->
                        addJsonObject { put("id", s.id); put("text", AlfredAlarms.describe(s)) }
                    }
                }
            })
            "alarm.cancel" -> {
                val gone = AlfredAlarms.cancel(ctx, args.str("match") ?: "")
                if (gone.isEmpty()) DeviceResult(reqId, false, "nessuna sveglia o timer corrisponde")
                else DeviceResult(reqId, true, "tolti: " + gone.joinToString("; ") { AlfredAlarms.describe(it) })
            }
            "dnd.set" -> {
                val on = (args["on"] as? JsonPrimitive)?.booleanOrNull ?: false
                val (ok, msg) = DndControl.set(ctx, on, (args["minutes"] as? JsonPrimitive)?.intOrNull)
                DeviceResult(reqId, ok, msg)
            }
            "places.set" -> {
                val fences = args["places"]?.let {
                    runCatching {
                        AlfredJson.decodeFromJsonElement(ListSerializer(com.alfred.app.places.PlaceFence.serializer()), it)
                    }.getOrNull()
                } ?: emptyList()
                val (ok, msg) = com.alfred.app.places.PlaceFences.set(ctx, fences)
                DeviceResult(reqId, ok, msg)
            }
            "location.now" -> {
                val loc = com.alfred.app.places.PlaceFences.currentLocation(ctx)
                if (loc == null) DeviceResult(reqId, false,
                    if (!com.alfred.app.places.PlaceFences.fine(ctx)) "manca il permesso della posizione precisa"
                    else "posizione non disponibile (GPS spento o nessun segnale)")
                else DeviceResult(reqId, true, data = buildJsonObject {
                    put("lat", loc.latitude); put("lng", loc.longitude); put("accuracy", loc.accuracy.toDouble())
                })
            }
            "dnd.plan" -> {
                val ws = args["windows"]?.let {
                    runCatching { AlfredJson.decodeFromJsonElement(ListSerializer(DndWindow.serializer()), it) }
                        .getOrNull()
                } ?: emptyList()
                val (ok, msg) = DndControl.applyPlan(ctx, ws)
                DeviceResult(reqId, ok, msg)
            }
            else -> DeviceResult(reqId, false, "comando sconosciuto: $cmd")
        }
    } catch (e: Exception) {
        Log.w(TAG, "Comando $cmd fallito", e)
        DeviceResult(reqId, false, "errore sul telefono (${e.javaClass.simpleName})")
    }

    /** App chiusa (comando arrivato da Firebase): l'esito va al server con POST /device/event. */
    suspend fun postResult(ctx: Context, res: DeviceResult) =
        postEvent(ctx, "device.result", AlfredJson.encodeToJsonElement(DeviceResult.serializer(), res))

    /** Un messaggio al server anche ad app chiusa: POST /device/event {type, payload}. */
    suspend fun postEvent(ctx: Context, type: String, payload: JsonElement) {
        val s = (ctx.applicationContext as AlfredApp).container.settings.settings.first()
        val base = ModelFiles.base(s.serverUrl) ?: return
        if (s.authToken.isEmpty()) return
        val body = buildJsonObject {
            put("type", type)
            put("payload", payload)
        }.toString().toRequestBody("application/json".toMediaType())
        runCatching {
            http.newCall(Request.Builder().url("$base/device/event").post(body)
                .header("Authorization", "Bearer ${s.authToken}").build()).execute().close()
        }.onFailure { Log.w(TAG, "Esito non inviato al server: ${it.message}") }
    }
}

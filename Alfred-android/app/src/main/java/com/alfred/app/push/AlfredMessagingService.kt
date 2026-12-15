package com.alfred.app.push

import android.util.Log
import com.alfred.app.container
import com.alfred.app.net.AlfredJson
import com.alfred.app.net.WeekPlan
import com.alfred.app.voice.Notifications
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage

/**
 * Firebase Cloud Messaging: arriva anche ad app chiusa.
 *
 * Messaggi "data" gestiti (campo `type`):
 *  - plan.proposal : {domain, title?, plan?}  → nuovo programma da confermare.
 *                    Se c'è `plan` (JSON WeekPlan) viene salvato subito come proposta,
 *                    altrimenti l'app lo scarica via WebSocket all'apertura.
 *  - reminder      : {title, body?, domain?}  → promemoria inviato dal server
 *  - concierge     : {title, body?}           → nuova proposta del concierge
 *  - chat          : {title?, body}           → messaggio di un agent
 * Un messaggio con solo `notification` (console Firebase) viene mostrato dal sistema quando l'app è in background.
 */
class AlfredMessagingService : FirebaseMessagingService() {

    override fun onNewToken(token: String) {
        Log.i(TAG, "Nuovo token FCM")
        container.repository.registerPushToken(token)
    }

    override fun onMessageReceived(message: RemoteMessage) {
        val data = message.data
        val repo = container.repository
        when (data["type"]) {
            "plan.proposal" -> {
                val domain = data["domain"] ?: return
                val plan = data["plan"]?.let {
                    runCatching { AlfredJson.decodeFromString(WeekPlan.serializer(), it) }.getOrNull()
                }
                if (plan != null) repo.receivePlan(plan.copy(domain = domain), fromPush = true)
                else {
                    Notifications.planProposal(this, domain, data["title"])
                    repo.requestPlan(domain) // se il socket è vivo lo scarica subito
                }
            }
            "reminder" -> Notifications.push(
                this, data["title"] ?: "Promemoria", data["body"], Notifications.routeFor(data["domain"]),
            )
            "concierge" -> {
                Notifications.push(this, data["title"] ?: "Nuove proposte dal concierge", data["body"], "concierge")
                repo.requestConcierge()
            }
            "chat" -> Notifications.push(this, data["title"] ?: "Alfred", data["body"], "chat")
            // versione nuova dell'app: push di soli dati, l'app si aggiorna da sola (AppUpdater)
            "app.update" -> container.updater.onAnnounced()
            // comando dal server con l'app chiusa (sveglia, timer, «Non disturbare»): esegue e manda l'esito
            "device.command" -> {
                val reqId = data["reqId"] ?: return
                val args = runCatching {
                    AlfredJson.parseToJsonElement(data["args"] ?: "{}") as kotlinx.serialization.json.JsonObject
                }.getOrElse { kotlinx.serialization.json.JsonObject(emptyMap()) }
                val res = com.alfred.app.device.DeviceCommands.handle(this, reqId, data["cmd"] ?: "", args)
                kotlinx.coroutines.runBlocking {
                    kotlinx.coroutines.withTimeoutOrNull(15_000) {
                        com.alfred.app.device.DeviceCommands.postResult(this@AlfredMessagingService, res)
                    }
                }
            }
            else -> message.notification?.let {
                Notifications.push(this, it.title ?: "Alfred", it.body, Notifications.routeFor(data["domain"]))
            }
        }
    }

    companion object {
        private const val TAG = "AlfredFCM"
    }
}

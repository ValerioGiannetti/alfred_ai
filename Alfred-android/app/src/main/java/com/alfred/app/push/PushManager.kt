package com.alfred.app.push

import android.content.Context
import android.util.Log
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging

/**
 * Recupera il token FCM. Se google-services.json non è nel progetto Firebase non è
 * inizializzato: l'app funziona lo stesso, solo senza push.
 */
object PushManager {
    private const val TAG = "PushManager"

    fun isAvailable(context: Context): Boolean =
        runCatching { FirebaseApp.getApps(context).isNotEmpty() }.getOrDefault(false)

    /** Stato leggibile in Impostazioni, per capire dove si ferma la catena delle push. */
    val status = kotlinx.coroutines.flow.MutableStateFlow("Non ancora verificato")

    fun fetchToken(context: Context, onToken: (String) -> Unit) {
        if (!isAvailable(context)) {
            Log.w(TAG, "Firebase non configurato (manca app/google-services.json): push disattivate")
            status.value = "✗ Firebase non configurato: l'app è stata compilata senza app/google-services.json"
            return
        }
        status.value = "Richiedo il token a Firebase…"
        runCatching {
            FirebaseMessaging.getInstance().token
                .addOnSuccessListener { token ->
                    if (token.isNullOrBlank()) status.value = "✗ Firebase ha restituito un token vuoto"
                    else { status.value = "Token ottenuto, lo invio al server…"; onToken(token) }
                }
                .addOnFailureListener {
                    Log.w(TAG, "Token FCM non disponibile", it)
                    status.value = "✗ Token non ottenuto: ${it.message ?: it.javaClass.simpleName}. " +
                        "Controlla Google Play Services, la connessione e che google-services.json sia del progetto giusto"
                }
        }.onFailure {
            Log.w(TAG, "FirebaseMessaging non disponibile", it)
            status.value = "✗ FirebaseMessaging non disponibile: ${it.message}"
        }
    }
}

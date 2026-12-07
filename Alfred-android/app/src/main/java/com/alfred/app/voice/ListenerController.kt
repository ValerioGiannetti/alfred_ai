package com.alfred.app.voice

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.content.ContextCompat

/** Avvio/arresto del servizio vocale dalla UI. Va chiamato con l'app in primo piano. */
object ListenerController {

    fun hasMicPermission(context: Context) =
        ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED

    /** Ascolto continuo della parola "Alfred". */
    fun start(context: Context) = send(context, AlfredListenerService.ACTION_START)

    /** Tocco sul microfono in chat: salta la wake word e ascolta subito il comando. */
    fun pushToTalk(context: Context) = send(context, AlfredListenerService.ACTION_PTT)

    /** Avvia la registrazione dell'impronta vocale (l'utente ripete "Alfred"). */
    fun startEnrollment(context: Context) = send(context, AlfredListenerService.ACTION_ENROLL)

    /** startService semplice: il servizio è già in foreground mentre registra. */
    fun cancelEnrollment(context: Context) {
        runCatching {
            context.startService(
                Intent(context, AlfredListenerService::class.java)
                    .setAction(AlfredListenerService.ACTION_ENROLL_CANCEL)
            )
        }
    }

    /** Prova del riconoscimento della voce: misura senza eseguire comandi. */
    fun startVoiceTest(context: Context) = send(context, AlfredListenerService.ACTION_TEST)

    fun stopVoiceTest(context: Context) {
        runCatching {
            context.startService(Intent(context, AlfredListenerService::class.java).setAction(AlfredListenerService.ACTION_TEST_STOP))
        }
    }

    fun stop(context: Context) {
        context.stopService(Intent(context, AlfredListenerService::class.java))
    }

    private fun send(context: Context, action: String) {
        if (!hasMicPermission(context)) return
        ContextCompat.startForegroundService(
            context,
            Intent(context, AlfredListenerService::class.java).setAction(action),
        )
    }
}

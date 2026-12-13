package com.alfred.app.voice

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.alfred.app.MainActivity
import com.alfred.app.R
import com.alfred.app.net.Domain
import com.alfred.app.net.ReminderSpec

object Notifications {
    const val CHANNEL_LISTEN = "alfred_listen"
    const val CHANNEL_REMINDERS = "alfred_reminders"
    const val CHANNEL_PLANS = "alfred_plans"
    const val CHANNEL_PUSH = "alfred_push"
    const val LISTEN_ID = 42

    /** Extra dell'Intent verso MainActivity: route da aprire (chat, nutrition, trainer, concierge). */
    const val EXTRA_DEST = "dest"

    private const val ORANGE = 0xFFFF6D00.toInt()

    fun createChannels(context: Context) {
        val nm = context.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannels(
            listOf(
                NotificationChannel(CHANNEL_LISTEN, "Ascolto Alfred", NotificationManager.IMPORTANCE_LOW).apply {
                    description = "Mostra quando Alfred è in ascolto della parola di attivazione"
                    setShowBadge(false)
                },
                NotificationChannel(CHANNEL_REMINDERS, "Promemoria piani", NotificationManager.IMPORTANCE_HIGH).apply {
                    description = "Pasti e allenamenti dei programmi confermati"
                },
                NotificationChannel(CHANNEL_PLANS, "Nuovi programmi", NotificationManager.IMPORTANCE_DEFAULT).apply {
                    description = "Programmi proposti dagli agent da confermare"
                },
                NotificationChannel(CHANNEL_PUSH, "Messaggi di Alfred", NotificationManager.IMPORTANCE_DEFAULT).apply {
                    description = "Notifiche push dal server (Firebase)"
                },
            )
        )
    }

    fun canNotify(context: Context) = Build.VERSION.SDK_INT < 33 ||
        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
        PackageManager.PERMISSION_GRANTED

    fun routeFor(domain: String?) = when (domain) {
        Domain.NUTRITION -> "nutrition"
        Domain.TRAINING -> "trainer"
        Domain.CONCIERGE -> "concierge"
        else -> "chat"
    }

    private fun openApp(context: Context, dest: String, requestCode: Int): PendingIntent =
        PendingIntent.getActivity(
            context, requestCode,
            Intent(context, MainActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
                .putExtra(EXTRA_DEST, dest),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )

    private fun notify(context: Context, id: Int, n: Notification) {
        if (!canNotify(context)) return
        context.getSystemService(NotificationManager::class.java).notify(id, n)
    }

    // ---------- Servizio vocale ----------

    fun listening(context: Context, text: String): Notification {
        val stop = PendingIntent.getService(
            context, 1,
            Intent(context, AlfredListenerService::class.java).setAction(AlfredListenerService.ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        return NotificationCompat.Builder(context, CHANNEL_LISTEN)
            .setSmallIcon(R.drawable.ic_stat_alfred)
            .setColor(ORANGE)
            .setContentTitle("Alfred")
            .setContentText(text)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .setContentIntent(openApp(context, "chat", 0))
            .addAction(0, "Disattiva", stop)
            .build()
    }

    fun update(context: Context, text: String) {
        context.getSystemService(NotificationManager::class.java)
            .notify(LISTEN_ID, listening(context, text))
    }

    // ---------- Promemoria piani ----------

    fun reminder(context: Context, spec: ReminderSpec, leadMinutes: Int) {
        val nutrition = spec.domain == Domain.NUTRITION
        val title = if (nutrition) "🍽 ${spec.time} · ${spec.title}" else "🏋️ ${spec.title}"
        val whenText = if (leadMinutes > 0) "Tra $leadMinutes min (alle ${spec.time})" else "Adesso, ${spec.time}"
        val body = listOfNotNull(whenText, spec.body).joinToString("\n")
        val n = NotificationCompat.Builder(context, CHANNEL_REMINDERS)
            .setSmallIcon(R.drawable.ic_stat_alfred)
            .setColor(ORANGE)
            .setContentTitle(title)
            .setContentText(whenText)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setSubText(Domain.label(spec.domain))
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setAutoCancel(true)
            .setContentIntent(openApp(context, routeFor(spec.domain), spec.key.hashCode()))
            .apply {
                if (spec.itemIndex >= 0) {
                    val done = PendingIntent.getBroadcast(
                        context, spec.key.hashCode(),
                        Intent(context, com.alfred.app.reminders.ReminderActionReceiver::class.java)
                            .setAction(com.alfred.app.reminders.ReminderActionReceiver.ACTION_DONE)
                            .setData(android.net.Uri.parse("alfred://done/${android.net.Uri.encode(spec.key)}"))
                            .putExtra(
                                com.alfred.app.reminders.ReminderReceiver.EXTRA_SPEC,
                                com.alfred.app.net.AlfredJson.encodeToString(ReminderSpec.serializer(), spec),
                            ),
                        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
                    )
                    addAction(0, if (nutrition) "✓ Mangiato" else "✓ Fatto", done)
                }
            }
            .build()
        notify(context, spec.key.hashCode(), n)
    }

    /** Un'ora dopo un pasto del piano non ancora segnato: "Hai mangiato?" con risposta in un tocco. */
    fun mealCheck(context: Context, spec: ReminderSpec) {
        fun action(act: String, code: Int) = PendingIntent.getBroadcast(
            context, spec.key.hashCode() + code,
            Intent(context, com.alfred.app.reminders.ReminderActionReceiver::class.java)
                .setAction(act)
                .setData(android.net.Uri.parse("alfred://$act/${android.net.Uri.encode(spec.key)}"))
                .putExtra(com.alfred.app.reminders.ReminderReceiver.EXTRA_SPEC,
                    com.alfred.app.net.AlfredJson.encodeToString(ReminderSpec.serializer(), spec)),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val n = NotificationCompat.Builder(context, CHANNEL_REMINDERS)
            .setSmallIcon(R.drawable.ic_stat_alfred)
            .setColor(ORANGE)
            .setContentTitle("Hai mangiato? · ${spec.title}")
            .setContentText(spec.body ?: "Segnalo per tenere il conto della giornata")
            .setStyle(NotificationCompat.BigTextStyle().bigText(
                listOfNotNull("Era previsto un'ora fa:", spec.body).joinToString("\n")))
            .setSubText(Domain.label(spec.domain))
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setAutoCancel(true)
            .setContentIntent(openApp(context, routeFor(spec.domain), spec.key.hashCode()))
            .addAction(0, "✓ Sì, come da piano", action(com.alfred.app.reminders.ReminderActionReceiver.ACTION_DONE, 1))
            .addAction(0, "📷 Altro", openApp(context, "food_scan", spec.key.hashCode() + 2))
            .addAction(0, "Salta", action(com.alfred.app.reminders.ReminderActionReceiver.ACTION_SKIP, 3))
            .build()
        notify(context, spec.key.hashCode(), n)
    }

    // ---------- Proposte di programma ----------

    fun planProposal(context: Context, domain: String, title: String?) {
        val n = NotificationCompat.Builder(context, CHANNEL_PLANS)
            .setSmallIcon(R.drawable.ic_stat_alfred)
            .setColor(ORANGE)
            .setContentTitle("${Domain.label(domain)}: nuovo programma")
            .setContentText(title ?: "Tocca per vederlo e confermarlo")
            .setAutoCancel(true)
            .setContentIntent(openApp(context, routeFor(domain), domain.hashCode()))
            .build()
        notify(context, 1000 + domain.hashCode() % 1000, n)
    }

    fun cancelProposal(context: Context, domain: String) {
        context.getSystemService(NotificationManager::class.java).cancel(1000 + domain.hashCode() % 1000)
    }

    // ---------- Push generiche dal server ----------

    fun push(context: Context, title: String, body: String?, dest: String) {
        val n = NotificationCompat.Builder(context, CHANNEL_PUSH)
            .setSmallIcon(R.drawable.ic_stat_alfred)
            .setColor(ORANGE)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setAutoCancel(true)
            .setContentIntent(openApp(context, dest, (title + body).hashCode()))
            .build()
        notify(context, (title + body + System.currentTimeMillis()).hashCode(), n)
    }

    /** Notifica che al tocco apre un Intent preciso (es. conferma di installazione dell'aggiornamento). */
    fun pushIntent(context: Context, title: String, body: String, target: Intent) {
        val pi = PendingIntent.getActivity(context, title.hashCode(), target,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = NotificationCompat.Builder(context, CHANNEL_PUSH)
            .setSmallIcon(R.drawable.ic_stat_alfred)
            .setColor(ORANGE)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setAutoCancel(true)
            .setContentIntent(pi)
            .build()
        notify(context, title.hashCode(), n)
    }
}

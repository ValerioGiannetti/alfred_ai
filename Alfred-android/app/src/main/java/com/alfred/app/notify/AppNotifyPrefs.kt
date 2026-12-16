package com.alfred.app.notify

import android.content.Context
import androidx.core.app.NotificationManagerCompat
import org.json.JSONObject

/**
 * Quali app seguire e come (Impostazioni › Notifiche delle app). Di partenza nessuna: ogni app è «Ignora».
 * Le app viste di recente servono solo a mostrarle nell'elenco (nome dell'app, mai il contenuto).
 */
object AppNotifyPrefs {
    private const val FILE = "app_notify"
    private const val KEY_CAT = "categories"
    private const val KEY_SEEN = "seen"
    private const val MAX_SEEN = 40

    private fun prefs(ctx: Context) = ctx.applicationContext.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    private fun read(ctx: Context, key: String): MutableMap<String, String> {
        val j = runCatching { JSONObject(prefs(ctx).getString(key, "{}") ?: "{}") }.getOrElse { JSONObject() }
        return j.keys().asSequence().associateWith { j.optString(it) }.toMutableMap()
    }

    private fun write(ctx: Context, key: String, m: Map<String, String>) =
        prefs(ctx).edit().putString(key, JSONObject(m).toString()).apply()

    fun category(ctx: Context, pkg: String): String = read(ctx, KEY_CAT)[pkg] ?: NotificationRules.IGNORE

    fun setCategory(ctx: Context, pkg: String, cat: String) {
        val m = read(ctx, KEY_CAT)
        if (cat == NotificationRules.IGNORE) m.remove(pkg) else m[pkg] = cat
        write(ctx, KEY_CAT, m)
    }

    /** package → nome dell'app, le più recenti per prime. */
    fun seen(ctx: Context): List<Pair<String, String>> = read(ctx, KEY_SEEN).toList()

    fun markSeen(ctx: Context, pkg: String) {
        val m = read(ctx, KEY_SEEN)
        if (m.containsKey(pkg)) return
        val label = runCatching {
            val pm = ctx.packageManager
            pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0)).toString()
        }.getOrDefault(pkg)
        val next = linkedMapOf(pkg to label).apply { putAll(m) }
        write(ctx, KEY_SEEN, next.entries.take(MAX_SEEN).associate { it.key to it.value })
    }

    fun appLabel(ctx: Context, pkg: String): String = read(ctx, KEY_SEEN)[pkg] ?: pkg

    fun listenerEnabled(ctx: Context) =
        NotificationManagerCompat.getEnabledListenerPackages(ctx).contains(ctx.packageName)
}

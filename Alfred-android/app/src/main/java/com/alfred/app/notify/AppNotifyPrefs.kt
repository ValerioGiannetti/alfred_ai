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
    private const val MAX_SEEN = 300      // solo un freno: l'elenco completo viene dalle app installate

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

    private fun labelOf(ctx: Context, pkg: String): String = runCatching {
        val pm = ctx.packageManager
        pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0)).toString()
    }.getOrDefault(pkg)

    fun markSeen(ctx: Context, pkg: String) {
        val m = read(ctx, KEY_SEEN)
        if (m[pkg].let { it != null && it != pkg }) return       // già vista, con il suo nome
        val label = labelOf(ctx, pkg)
        val next = linkedMapOf(pkg to label).apply { putAll(m) }
        write(ctx, KEY_SEEN, next.entries.take(MAX_SEEN).associate { it.key to it.value })
    }

    fun appLabel(ctx: Context, pkg: String): String = read(ctx, KEY_SEEN)[pkg]?.takeIf { it != pkg } ?: labelOf(ctx, pkg)

    /**
     * Tutte le app installate con un'icona nel launcher (visibili grazie a `<queries>` MAIN/LAUNCHER nel manifest,
     * senza QUERY_ALL_PACKAGES), in ordine alfabetico. Solo nomi: non si legge niente delle app.
     */
    fun installedApps(ctx: Context): List<Pair<String, String>> {
        val pm = ctx.packageManager
        val intent = android.content.Intent(android.content.Intent.ACTION_MAIN)
            .addCategory(android.content.Intent.CATEGORY_LAUNCHER)
        val collator = java.text.Collator.getInstance(java.util.Locale.ITALIAN)
        return runCatching { pm.queryIntentActivities(intent, 0) }.getOrDefault(emptyList())
            .mapNotNull { ri ->
                val pkg = ri.activityInfo?.packageName ?: return@mapNotNull null
                if (pkg == ctx.packageName) null else pkg to ri.loadLabel(pm).toString()
            }
            .distinctBy { it.first }
            .sortedWith { a, b -> collator.compare(a.second, b.second) }
    }

    data class AppRow(val pkg: String, val label: String, val category: String, val group: Int)

    /** Elenco per le Impostazioni: 0 = attive, 1 = viste di recente, 2 = tutte le altre. */
    fun rows(ctx: Context): List<AppRow> {
        val cats = read(ctx, KEY_CAT)
        val seen = read(ctx, KEY_SEEN)
        val installed = installedApps(ctx)
        val labels = installed.toMap() + seen.filterValues { it.isNotBlank() }.mapValues { (k, v) ->
            if (v == k) installed.toMap()[k] ?: v else v
        }
        val all = (installed.map { it.first } + seen.keys + cats.keys).distinct()
        val collator = java.text.Collator.getInstance(java.util.Locale.ITALIAN)
        return all.map { pkg ->
            val cat = cats[pkg] ?: NotificationRules.IGNORE
            val group = when {
                cat != NotificationRules.IGNORE -> 0
                seen.containsKey(pkg) -> 1
                else -> 2
            }
            AppRow(pkg, labels[pkg] ?: pkg, cat, group)
        }.sortedWith(compareBy<AppRow> { it.group }.thenComparator { a, b -> collator.compare(a.label, b.label) })
    }

    fun listenerEnabled(ctx: Context) =
        NotificationManagerCompat.getEnabledListenerPackages(ctx).contains(ctx.packageName)
}

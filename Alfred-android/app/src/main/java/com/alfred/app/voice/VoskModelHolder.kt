package com.alfred.app.voice

import android.content.Context
import android.util.Log
import com.alfred.app.AlfredApp
import com.alfred.app.ui.components.ModelFiles
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import org.vosk.Model
import org.vosk.SpeakerModel
import org.vosk.android.StorageService
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.TimeUnit
import java.util.zip.ZipInputStream

/**
 * Modelli Vosk:
 *  - model-en  : usato SOLO per la wake word, perché "alfred" è nel suo vocabolario
 *  - model-it  : trascrizione dei comandi in italiano
 *  - model-spk : riconoscimento del parlante (x-vector), per rispondere solo alla tua voce
 *
 * Da dove arrivano:
 *  - di norma dal SERVER di Alfred (backend voice_models.py): si scaricano una volta, al primo avvio della voce o
 *    quando cambia la versione, con controllo dell'impronta SHA-256, e restano in files/vosk/. Così l'APK pesa
 *    pochi MB e gli aggiornamenti non li riscaricano;
 *  - se l'APK li contiene negli assets (compilato in locale con scripts/download_vosk_model.sh) si usano quelli.
 */
class VoskModels(
    val wake: Model,
    /** true se la wake word usa il modello inglese (match esatto di "alfred"). */
    val wakeIsEnglish: Boolean,
    val command: Model,
    val speaker: SpeakerModel?,
)

object VoskModelHolder {
    private const val TAG = "VoskModels"
    @Volatile private var models: VoskModels? = null
    private val mutex = Mutex()
    private val http = OkHttpClient.Builder().connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS).build()

    /** [progress] riceve frasi come "Scarico i modelli vocali: 40%" (solo al primo download). */
    suspend fun get(context: Context, progress: (String) -> Unit = {}): VoskModels = models ?: mutex.withLock {
        models ?: load(context.applicationContext, progress).also { models = it }
    }

    private fun inAssets(context: Context, name: String) =
        runCatching { context.assets.list(name)?.isNotEmpty() == true }.getOrDefault(false)

    private suspend fun load(context: Context, progress: (String) -> Unit): VoskModels = withContext(Dispatchers.IO) {
        val local = if (inAssets(context, "model-it")) null else download(context, progress)
        fun path(name: String): String? = when {
            inAssets(context, name) -> StorageService.sync(context, name, "vosk-$name")
            else -> local?.get(name)
        }
        val itPath = path("model-it") ?: error("Modelli vocali non ancora scaricati: serve la connessione al server")
        val command = Model(itPath)
        val en = runCatching { Model(path("model-en") ?: error("assente")) }
            .onFailure { Log.w(TAG, "model-en assente: la wake word userà il modello italiano", it) }
            .getOrNull()
        val spk = runCatching { SpeakerModel(path("model-spk") ?: error("assente")) }
            .onFailure { Log.w(TAG, "model-spk assente: verifica della voce disabilitata", it) }
            .getOrNull()
        VoskModels(wake = en ?: command, wakeIsEnglish = en != null, command = command, speaker = spk)
    }

    /**
     * Modelli dal server: quelli già scaricati (della versione giusta) si tengono, gli altri si scaricano.
     * @return nome → cartella del modello. Se il server non risponde, quelli già presenti sul telefono.
     */
    private suspend fun download(context: Context, progress: (String) -> Unit): Map<String, String> {
        val root = File(context.filesDir, "vosk").apply { mkdirs() }
        val have = installed(root)
        val settings = (context as AlfredApp).container.settings.settings.first()
        val base = ModelFiles.base(settings.serverUrl)
        if (base == null || settings.authToken.isEmpty()) return have
        val list = runCatching {
            http.newCall(Request.Builder().url("$base/voice/models")
                .header("Authorization", "Bearer ${settings.authToken}").build()).execute().use { r ->
                if (!r.isSuccessful) error("HTTP ${r.code}")
                JSONObject(r.body!!.string()).getJSONArray("models")
            }
        }.onFailure { Log.w(TAG, "Elenco dei modelli dal server non disponibile: ${it.message}") }.getOrNull()
            ?: return have
        val todo = (0 until list.length()).map { list.getJSONObject(it) }
            .filter { m -> File(root, "${m.getString("name")}/.versione").takeIf { it.isFile }?.readText() != m.getString("version") }
        val total = todo.sumOf { it.getLong("size") }.coerceAtLeast(1)
        var done = 0L
        for (m in todo) {
            val name = m.getString("name")
            val version = m.getString("version")
            Log.i(TAG, "Scarico $version")
            val zip = File(context.cacheDir, "$name.zip.part")
            val md = MessageDigest.getInstance("SHA-256")
            runCatching {
                http.newCall(Request.Builder().url(base + m.getString("url"))
                    .header("Authorization", "Bearer ${settings.authToken}").build()).execute().use { r ->
                    if (!r.isSuccessful) error("HTTP ${r.code}")
                    r.body!!.byteStream().use { input ->
                        zip.outputStream().use { out ->
                            val buf = ByteArray(256 * 1024)
                            var last = -1
                            while (true) {
                                val n = input.read(buf)
                                if (n < 0) break
                                out.write(buf, 0, n)
                                md.update(buf, 0, n)
                                done += n
                                val pct = (done * 100 / total).toInt()
                                if (pct != last) { last = pct; progress("Scarico i modelli vocali: $pct%") }
                            }
                        }
                    }
                }
                val sha = md.digest().joinToString("") { "%02x".format(it) }
                if (sha != m.getString("sha256")) error("impronta diversa: download rovinato")
                progress("Preparo i modelli vocali…")
                val tmp = File(root, "$name.tmp").apply { deleteRecursively(); mkdirs() }
                unzip(zip, tmp)
                File(tmp, "$version/uuid").writeText(version)
                File(tmp, ".versione").writeText(version)
                val dest = File(root, name)
                dest.deleteRecursively()
                if (!tmp.renameTo(dest)) error("non riesco a spostare il modello")
            }.onFailure { Log.w(TAG, "Modello $name non scaricato: ${it.message}") }
            zip.delete()
        }
        return installed(root)
    }

    /** nome → cartella del modello, per quelli completi sul telefono. */
    private fun installed(root: File): Map<String, String> = root.listFiles().orEmpty()
        .filter { it.isDirectory && File(it, ".versione").isFile }
        .mapNotNull { dir -> val v = File(dir, ".versione").readText(); File(dir, v).takeIf { it.isDirectory }?.let { dir.name to it.absolutePath } }
        .toMap()

    private fun unzip(zip: File, dest: File) {
        val canonical = dest.canonicalPath + File.separator
        ZipInputStream(zip.inputStream().buffered()).use { z ->
            while (true) {
                val e = z.nextEntry ?: break
                val f = File(dest, e.name)
                if (!f.canonicalPath.startsWith(canonical)) error("percorso non valido nello zip: ${e.name}")
                if (e.isDirectory) f.mkdirs() else {
                    f.parentFile?.mkdirs()
                    f.outputStream().use { z.copyTo(it) }
                }
            }
        }
    }
}

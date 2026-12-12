package com.alfred.app.data

import android.content.ContentUris
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import android.provider.MediaStore
import android.util.Size
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import java.security.MessageDigest
import kotlin.coroutines.coroutineContext

/**
 * Pulizia del telefono: tutto avviene SUL TELEFONO, niente file va al server.
 *
 * Cerca tra foto e video (MediaStore) e, fino ad Android 12, anche nei Download:
 * - doppioni esatti: stessa dimensione, poi stessa impronta del contenuto (SHA-256; per i file grandi
 *   l'inizio e la fine, più la dimensione); del gruppo resta il più vecchio;
 * - foto quasi uguali: scattate a meno di 2 minuti l'una dall'altra e con la stessa "impronta visiva"
 *   (dHash 64 bit su una miniatura, differenza ≤ 6 bit); resta la più grande;
 * - video grandi (oltre 300 MB), solo da guardare: non sono preselezionati;
 * - download vecchi (oltre 180 giorni) e APK già scaricati.
 * Si cancella con il cestino di sistema (Android 11+): il telefono chiede conferma e tiene i file 30 giorni.
 */
object PhoneCleanup {
    enum class Kind(val label: String, val preselect: Boolean) {
        DUPLICATE("Doppioni", true),
        SIMILAR("Foto quasi uguali", false),
        LARGE("Video grandi", false),
        OLD_DOWNLOAD("Download vecchi e APK", true),
    }

    data class Item(
        val uri: Uri,
        val name: String,
        val size: Long,
        val date: Long,          // ms
        val mime: String,
        val folder: String,
        val kind: Kind,
        val reason: String,
        val group: String? = null,
    )

    data class Report(val items: List<Item>, val scanned: Int, val limited: Boolean) {
        val bytes: Long get() = items.sumOf { it.size }
        fun byKind(k: Kind) = items.filter { it.kind == k }
    }

    private data class Media(
        val uri: Uri, val name: String, val size: Long, val date: Long, val mime: String, val folder: String,
        val image: Boolean,
    )

    private const val DAY = 86_400_000L
    private const val BIG_VIDEO = 300L * 1024 * 1024
    private const val FULL_HASH_LIMIT = 50L * 1024 * 1024
    private const val SIMILAR_WINDOW = 2 * 60_000L
    private const val SIMILAR_BITS = 6

    /** I permessi da chiedere per leggere foto e video (e, fino ad Android 12, i download). */
    fun permissions(): Array<String> =
        if (Build.VERSION.SDK_INT >= 33) arrayOf(android.Manifest.permission.READ_MEDIA_IMAGES,
            android.Manifest.permission.READ_MEDIA_VIDEO)
        else arrayOf(android.Manifest.permission.READ_EXTERNAL_STORAGE)

    /** Il cestino di sistema c'è da Android 11. */
    val canTrash: Boolean get() = Build.VERSION.SDK_INT >= 30

    suspend fun scan(ctx: Context, onProgress: (String) -> Unit = {}): Report = withContext(Dispatchers.IO) {
        onProgress("Leggo foto e video…")
        val media = query(ctx, MediaStore.Images.Media.EXTERNAL_CONTENT_URI, true) +
            query(ctx, MediaStore.Video.Media.EXTERNAL_CONTENT_URI, false)
        val out = mutableListOf<Item>()
        val taken = mutableSetOf<Uri>()

        // doppioni esatti
        onProgress("Cerco i doppioni…")
        media.filter { it.size > 0 }.groupBy { it.size }.values.filter { it.size > 1 }.forEach { same ->
            coroutineContext.ensureActive()
            same.groupBy { fingerprint(ctx, it) }.filterKeys { it != null }.values.filter { it.size > 1 }
                .forEach { group ->
                    val sorted = group.sortedBy { it.date }
                    val keep = sorted.first()
                    sorted.drop(1).forEach { m ->
                        out += m.item(Kind.DUPLICATE, "uguale a ${keep.name} (${keep.folder})", keep.uri.toString())
                        taken += m.uri
                    }
                }
        }

        // foto quasi uguali (raffiche, la stessa foto salvata due volte)
        onProgress("Confronto le foto simili…")
        val photos = media.filter { it.image && it.uri !in taken }.sortedBy { it.date }
        val hashes = HashMap<Uri, Long?>()
        fun hashOf(m: Media) = hashes.getOrPut(m.uri) { dHash(ctx, m.uri) }
        var i = 0
        while (i < photos.size) {
            coroutineContext.ensureActive()
            val group = mutableListOf(photos[i])
            var j = i + 1
            while (j < photos.size && photos[j].date - photos[i].date <= SIMILAR_WINDOW) {
                val a = hashOf(photos[i]); val b = hashOf(photos[j])
                if (a != null && b != null && java.lang.Long.bitCount(a xor b) <= SIMILAR_BITS) group += photos[j]
                j++
            }
            if (group.size > 1) {
                val keep = group.maxBy { it.size }
                group.filter { it != keep }.forEach { m ->
                    out += m.item(Kind.SIMILAR, "simile a ${keep.name}", keep.uri.toString())
                    taken += m.uri
                }
                i = photos.indexOf(group.last()) + 1
            } else i++
        }

        // video grandi
        media.filter { !it.image && it.size >= BIG_VIDEO && it.uri !in taken }.forEach {
            out += it.item(Kind.LARGE, "video da ${human(it.size)}")
        }

        // download vecchi e APK (fino ad Android 12: da Android 13 l'app non vede i file delle altre app)
        val limited = Build.VERSION.SDK_INT >= 33
        if (!limited) {
            onProgress("Guardo i download…")
            val now = System.currentTimeMillis()
            downloads(ctx).filter { it.uri !in taken }.forEach { d ->
                val apk = d.name.endsWith(".apk", true) || d.mime == "application/vnd.android.package-archive"
                if (apk) out += d.item(Kind.OLD_DOWNLOAD, "pacchetto d'installazione (APK)")
                else if (now - d.date > 180 * DAY) out += d.item(Kind.OLD_DOWNLOAD, "scaricato più di 6 mesi fa")
            }
        }
        Report(out, media.size, limited)
    }

    private fun Media.item(kind: Kind, reason: String, group: String? = null) =
        Item(uri, name, size, date, mime, folder, kind, reason, group)

    private fun query(ctx: Context, collection: Uri, image: Boolean): List<Media> {
        val cols = mutableListOf(MediaStore.MediaColumns._ID, MediaStore.MediaColumns.DISPLAY_NAME,
            MediaStore.MediaColumns.SIZE, MediaStore.MediaColumns.DATE_MODIFIED, MediaStore.MediaColumns.MIME_TYPE,
            MediaStore.MediaColumns.DATE_TAKEN, MediaStore.MediaColumns.BUCKET_DISPLAY_NAME)
        val out = mutableListOf<Media>()
        runCatching {
            ctx.contentResolver.query(collection, cols.toTypedArray(), null, null, null)?.use { c ->
                val id = c.getColumnIndexOrThrow(cols[0]); val name = c.getColumnIndexOrThrow(cols[1])
                val size = c.getColumnIndexOrThrow(cols[2]); val mod = c.getColumnIndexOrThrow(cols[3])
                val mime = c.getColumnIndexOrThrow(cols[4]); val taken = c.getColumnIndex(cols[5])
                val bucket = c.getColumnIndex(cols[6])
                while (c.moveToNext()) {
                    val t = if (taken >= 0 && !c.isNull(taken)) c.getLong(taken) else c.getLong(mod) * 1000
                    out += Media(ContentUris.withAppendedId(collection, c.getLong(id)), c.getString(name) ?: "?",
                        c.getLong(size), t, c.getString(mime) ?: "", if (bucket >= 0) c.getString(bucket) ?: "" else "",
                        image)
                }
            }
        }
        return out
    }

    @Suppress("DEPRECATION")
    private fun downloads(ctx: Context): List<Media> {
        val files = MediaStore.Files.getContentUri("external")
        val out = mutableListOf<Media>()
        runCatching {
            ctx.contentResolver.query(files, arrayOf(MediaStore.Files.FileColumns._ID,
                MediaStore.Files.FileColumns.DISPLAY_NAME, MediaStore.Files.FileColumns.SIZE,
                MediaStore.Files.FileColumns.DATE_MODIFIED, MediaStore.Files.FileColumns.MIME_TYPE,
                MediaStore.Files.FileColumns.DATA),
                "${MediaStore.Files.FileColumns.DATA} LIKE ?", arrayOf("%/Download/%"), null)?.use { c ->
                while (c.moveToNext()) {
                    out += Media(ContentUris.withAppendedId(files, c.getLong(0)), c.getString(1) ?: "?", c.getLong(2),
                        c.getLong(3) * 1000, c.getString(4) ?: "", "Download", false)
                }
            }
        }
        return out
    }

    /** Impronta del contenuto: SHA-256 di tutto (fino a 50 MB) o di inizio+fine+dimensione (file grandi). */
    private fun fingerprint(ctx: Context, m: Media): String? = runCatching {
        val md = MessageDigest.getInstance("SHA-256")
        ctx.contentResolver.openInputStream(m.uri)?.use { input ->
            val buf = ByteArray(1 shl 16)
            if (m.size <= FULL_HASH_LIMIT) {
                while (true) { val n = input.read(buf); if (n < 0) break; md.update(buf, 0, n) }
            } else {
                var left = 1L shl 20
                while (left > 0) { val n = input.read(buf, 0, minOf(buf.size.toLong(), left).toInt()); if (n < 0) break; md.update(buf, 0, n); left -= n }
                input.skip(m.size - (2L shl 20))
                while (true) { val n = input.read(buf); if (n < 0) break; md.update(buf, 0, n) }
                md.update(m.size.toString().toByteArray())
            }
        } ?: return null
        md.digest().joinToString("") { "%02x".format(it) }
    }.getOrNull()

    /** dHash: miniatura 9×8 in scala di grigi, un bit per "il pixel a destra è più chiaro". */
    private fun dHash(ctx: Context, uri: Uri): Long? = runCatching {
        val bmp: Bitmap = if (Build.VERSION.SDK_INT >= 29) ctx.contentResolver.loadThumbnail(uri, Size(64, 64), null)
        else ctx.contentResolver.openInputStream(uri)?.use {
            BitmapFactory.decodeStream(it, null, BitmapFactory.Options().apply { inSampleSize = 16 })
        } ?: return null
        val small = Bitmap.createScaledBitmap(bmp, 9, 8, true)
        var h = 0L
        for (y in 0 until 8) for (x in 0 until 8) {
            if (gray(small.getPixel(x + 1, y)) > gray(small.getPixel(x, y))) h = h or (1L shl (y * 8 + x))
        }
        h
    }.getOrNull()

    private fun gray(p: Int) = ((p shr 16 and 0xFF) * 299 + (p shr 8 and 0xFF) * 587 + (p and 0xFF) * 114) / 1000

    fun human(n: Long): String = when {
        n >= 1L shl 30 -> "%.1f GB".format(n / (1L shl 30).toDouble())
        n >= 1L shl 20 -> "%.1f MB".format(n / (1L shl 20).toDouble())
        n >= 1L shl 10 -> "%.0f KB".format(n / 1024.0)
        else -> "$n B"
    }
}

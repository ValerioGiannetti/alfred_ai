package com.alfred.app.ui.food

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.ImageDecoder
import android.graphics.Matrix
import android.net.Uri
import android.os.Build
import android.util.Log
import com.alfred.app.net.DetectedLabel
import com.google.mlkit.common.model.LocalModel
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.label.ImageLabeler
import com.google.mlkit.vision.label.ImageLabeling
import com.google.mlkit.vision.label.custom.CustomImageLabelerOptions
import com.google.mlkit.vision.label.defaults.ImageLabelerOptions
import java.io.ByteArrayOutputStream
import java.util.Locale

/**
 * Riconoscimento del cibo SUL TELEFONO, in tempo reale.
 *
 * - Se in assets c'è `food_v1.tflite` (Google AIY "vision classifier food V1", ~2000 piatti,
 *   vedi scripts/download_food_model.sh) usa quello: riconosce il piatto specifico.
 * - Altrimenti usa il labeler base di ML Kit filtrando le etichette alimentari:
 *   capisce "è cibo / pizza / pane / frutta…" ma non il piatto preciso.
 *
 * Il telefono riconosce COSA è; le calorie (porzione, grammi, macro) le stima l'agent
 * sul server partendo da foto + etichette.
 */
class FoodLabeler(context: Context) : AutoCloseable {

    val usesFoodModel: Boolean = runCatching {
        context.assets.list("")?.contains(FOOD_MODEL) == true
    }.getOrDefault(false)

    private val labeler: ImageLabeler = if (usesFoodModel) {
        val model = LocalModel.Builder().setAssetFilePath(FOOD_MODEL).build()
        ImageLabeling.getClient(
            CustomImageLabelerOptions.Builder(model)
                .setConfidenceThreshold(0.25f)
                .setMaxResultCount(5)
                .build()
        )
    } else {
        Log.w(TAG, "$FOOD_MODEL non trovato: uso il labeler base (meno preciso sui piatti)")
        ImageLabeling.getClient(ImageLabelerOptions.Builder().setConfidenceThreshold(0.55f).build())
    }

    /** Analizza un frame/foto. Il callback riceve i cibi ordinati per confidenza. */
    fun process(image: InputImage, onDone: (List<DetectedLabel>) -> Unit, onComplete: () -> Unit = {}) {
        labeler.process(image)
            .addOnSuccessListener { labels ->
                onDone(
                    labels.asSequence()
                        .map { DetectedLabel(prettify(it.text), it.confidence) }
                        .filter { usesFoodModel && it.name.isNotBlank() && !it.name.startsWith("_") || isFoodLabel(it.name) }
                        .sortedByDescending { it.confidence }
                        .toList()
                )
            }
            .addOnFailureListener { Log.w(TAG, "Labeling fallito", it) }
            .addOnCompleteListener { onComplete() }
    }

    override fun close() = labeler.close()

    private fun prettify(s: String) = s.replace('_', ' ').trim()
        .replaceFirstChar { if (it.isLowerCase()) it.titlecase(Locale.ROOT) else it.toString() }

    companion object {
        private const val TAG = "FoodLabeler"
        const val FOOD_MODEL = "food_v1.tflite"

        /** Etichette del modello base ML Kit che indicano cibo. */
        private val FOOD_WORDS = setOf(
            "food", "fast food", "pizza", "bread", "cake", "cookie", "dessert", "fruit", "vegetable",
            "salad", "pasta", "noodle", "rice", "meat", "sushi", "sandwich", "hamburger", "hot dog",
            "soup", "cheese", "egg", "fish", "chicken", "steak", "dish", "cuisine", "meal", "breakfast",
            "lunch", "dinner", "snack", "baked goods", "pastry", "ice cream", "chocolate", "coffee",
            "juice", "wine", "beer", "drink", "seafood", "taco", "burrito", "banana", "apple", "orange",
        )

        fun isFoodLabel(name: String) = name.lowercase(Locale.ROOT).let { n -> FOOD_WORDS.any { n.contains(it) } }
    }
}

/** Utility immagini: ridimensiona (lato lungo ≤ 1024 px) e comprime in JPEG per l'invio al server. */
object FoodImages {
    const val MAX_SIDE = 1024

    fun scaled(src: Bitmap, rotationDegrees: Int = 0, maxSide: Int = MAX_SIDE): Bitmap {
        val scale = minOf(1f, maxSide.toFloat() / maxOf(src.width, src.height))
        val m = Matrix().apply {
            if (rotationDegrees != 0) postRotate(rotationDegrees.toFloat())
            postScale(scale, scale)
        }
        return if (scale == 1f && rotationDegrees == 0) src
        else Bitmap.createBitmap(src, 0, 0, src.width, src.height, m, true)
    }

    /** JPEG < ~400 KB (il server WebSocket Python ha di default max_size = 1 MB). */
    fun jpeg(bitmap: Bitmap): ByteArray {
        var quality = 82
        var bytes: ByteArray
        do {
            bytes = ByteArrayOutputStream().use { out ->
                bitmap.compress(Bitmap.CompressFormat.JPEG, quality, out); out.toByteArray()
            }
            quality -= 12
        } while (bytes.size > 400_000 && quality > 40)
        return bytes
    }

    /** Foto dalla galleria (con orientamento EXIF gestito da ImageDecoder su Android 9+). */
    fun fromUri(context: Context, uri: Uri): Bitmap? = runCatching {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            ImageDecoder.decodeBitmap(ImageDecoder.createSource(context.contentResolver, uri)) { dec, info, _ ->
                val s = info.size
                val scale = minOf(1f, MAX_SIDE.toFloat() / maxOf(s.width, s.height))
                dec.setTargetSize((s.width * scale).toInt(), (s.height * scale).toInt())
                dec.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
            }
        } else {
            context.contentResolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it) }?.let { scaled(it) }
        }
    }.getOrNull()
}

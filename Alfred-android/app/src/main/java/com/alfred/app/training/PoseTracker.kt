package com.alfred.app.training

import android.content.Context
import android.graphics.Bitmap
import android.util.Log
import com.google.mediapipe.framework.image.BitmapImageBuilder
import com.google.mediapipe.tasks.core.BaseOptions
import com.google.mediapipe.tasks.vision.core.RunningMode
import com.google.mediapipe.tasks.vision.poselandmarker.PoseLandmarker
import com.google.mediapipe.tasks.vision.poselandmarker.PoseLandmarkerResult

/** Una posa rilevata: punti 2D normalizzati (per disegnare) + 3D world (per gli angoli). */
class PoseFrame(
    /** x,y in 0..1 rispetto all'immagine analizzata (già ruotata e, se frontale, specchiata). */
    val image: List<P3>,
    val world: List<P3>,
    val visibility: FloatArray,
    val imageWidth: Int,
    val imageHeight: Int,
    val timestampMs: Long,
)

/**
 * MediaPipe Pose Landmarker in modalità LIVE_STREAM (sul telefono, nessun dato inviato).
 * Modello in assets: pose_landmarker_full.task (o _lite), vedi scripts/download_pose_model.sh.
 */
class PoseTracker(
    context: Context,
    private val onPose: (PoseFrame?) -> Unit,
    private val onError: (String) -> Unit,
) : AutoCloseable {

    private val landmarker: PoseLandmarker?
    private var lastTs = 0L

    init {
        val model = MODELS.firstOrNull { name ->
            runCatching { context.assets.list("")?.contains(name) == true }.getOrDefault(false)
        }
        landmarker = if (model == null) {
            onError("Modello di posa mancante: esegui scripts/download_pose_model.sh")
            null
        } else runCatching {
            PoseLandmarker.createFromOptions(
                context,
                PoseLandmarker.PoseLandmarkerOptions.builder()
                    .setBaseOptions(BaseOptions.builder().setModelAssetPath(model).build())
                    .setRunningMode(RunningMode.LIVE_STREAM)
                    .setNumPoses(1)
                    .setMinPoseDetectionConfidence(0.5f)
                    .setMinPosePresenceConfidence(0.5f)
                    .setMinTrackingConfidence(0.5f)
                    .setResultListener { result: PoseLandmarkerResult, input ->
                        onPose(toFrame(result, input.width, input.height))
                    }
                    .setErrorListener { e -> Log.w(TAG, "Pose error", e) }
                    .build(),
            )
        }.onFailure {
            Log.e(TAG, "PoseLandmarker non inizializzato", it)
            onError("Impossibile avviare il riconoscimento della posa")
        }.getOrNull()
    }

    val isReady get() = landmarker != null

    /** Bitmap ARGB_8888 già ruotata in verticale. I timestamp devono crescere sempre. */
    fun process(bitmap: Bitmap, timestampMs: Long) {
        val lm = landmarker ?: return
        val ts = if (timestampMs <= lastTs) lastTs + 1 else timestampMs
        lastTs = ts
        runCatching { lm.detectAsync(BitmapImageBuilder(bitmap).build(), ts) }
            .onFailure { Log.w(TAG, "detectAsync", it) }
    }

    private fun toFrame(r: PoseLandmarkerResult, w: Int, h: Int): PoseFrame? {
        val img = r.landmarks().firstOrNull() ?: return null
        val world = r.worldLandmarks().firstOrNull() ?: return null
        if (img.size < 33 || world.size < 33) return null
        return PoseFrame(
            image = img.map { P3(it.x(), it.y(), it.z()) },
            world = world.map { P3(it.x(), it.y(), it.z()) },
            visibility = FloatArray(img.size) { i -> img[i].visibility().orElse(0f) },
            imageWidth = w, imageHeight = h,
            timestampMs = r.timestampMs(),
        )
    }

    override fun close() {
        runCatching { landmarker?.close() }
    }

    companion object {
        private const val TAG = "PoseTracker"
        /** Il primo presente viene usato: full = più preciso, lite = più veloce. */
        val MODELS = listOf("pose_landmarker_full.task", "pose_landmarker_lite.task")
    }
}

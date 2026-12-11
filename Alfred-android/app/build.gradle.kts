plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlin.plugin.serialization")
}

// Firebase si attiva solo se hai messo app/google-services.json (scaricato dalla console Firebase).
// Senza il file l'app compila e funziona, solo senza notifiche push.
if (file("google-services.json").exists()) {
    apply(plugin = "com.google.gms.google-services")
} else {
    logger.warn("⚠ app/google-services.json mancante: Firebase Cloud Messaging disattivato")
}

android {
    namespace = "com.alfred.app"
    // 36: richiesto da Health Connect 1.1.0 (con AGP ≥ 8.9.1). targetSdk resta 35: nessun cambio di comportamento
    compileSdk = 36

    defaultConfig {
        applicationId = "com.alfred.app"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    androidResources {
        // il modello TFLite va letto non compresso da ML Kit
        noCompress += listOf("tflite", "task")
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2024.10.01")
    implementation(composeBom)

    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-process:2.8.7")
    implementation("androidx.navigation:navigation-compose:2.8.4")
    implementation("androidx.datastore:datastore-preferences:1.1.1")

    // Blocco dell'app: impronta/volto (BiometricPrompt richiede FragmentActivity)
    implementation("androidx.biometric:biometric:1.1.0")
    implementation("androidx.fragment:fragment-ktx:1.8.5")

    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.compose.ui:ui-tooling-preview")
    debugImplementation("androidx.compose.ui:ui-tooling")

    // Rete: WebSocket (wss) + JSON
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.7.3")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")

    // Firebase Cloud Messaging (push)
    implementation(platform("com.google.firebase:firebase-bom:33.6.0"))
    implementation("com.google.firebase:firebase-messaging")

    // Scanner del cibo: fotocamera live + riconoscimento sul telefono
    val camerax = "1.4.0"
    implementation("androidx.camera:camera-core:$camerax")
    implementation("androidx.camera:camera-camera2:$camerax")
    implementation("androidx.camera:camera-lifecycle:$camerax")
    implementation("androidx.camera:camera-view:$camerax")
    implementation("com.google.mlkit:image-labeling:17.0.9")          // modello base (fallback)
    implementation("com.google.mlkit:image-labeling-custom:17.0.3")   // modello cibo AIY food_V1
    // Dispensa: codici a barre (anche 2D GS1 con la scadenza) e lettura della data, sul telefono
    implementation("com.google.mlkit:barcode-scanning:17.3.0")
    implementation("com.google.mlkit:text-recognition:16.0.1")

    // Coach allenamento: riconoscimento della posa sul telefono (MediaPipe Pose Landmarker).
    // Versione FISSA: con latest.release Gradle ha preso la 1.3.0, che richiede minSdk 28 (l'app è minSdk 26).
    // 0.10.14 è l'ultima della serie 0.10 usata dal coach (PoseTracker) e funziona da minSdk 24.
    // Per passare alla 1.x serve alzare minSdk a 28 (Android 9) e ricontrollare l'API di PoseLandmarker.
    implementation("com.google.mediapipe:tasks-vision:0.10.14")

    // Immagini delle card concierge
    implementation("io.coil-kt:coil-compose:2.7.0")
    implementation("io.coil-kt:coil-svg:2.7.0")          // disegni dell'Officina (SVG)
    implementation("androidx.webkit:webkit:1.12.1")       // visore 3D dei modelli (model-viewer in WebView)

    // Health Connect: passi, battito e sonno (anche dal bracciale dell'Officina). 1.1.0 stabile, minSdk 26.
    implementation("androidx.health.connect:connect-client:1.1.0")

    // Riconoscimento vocale offline (wake word "Alfred" + comando)
    implementation("com.alphacephei:vosk-android:0.3.47@aar")
    implementation("net.java.dev.jna:jna:5.13.0@aar")
}

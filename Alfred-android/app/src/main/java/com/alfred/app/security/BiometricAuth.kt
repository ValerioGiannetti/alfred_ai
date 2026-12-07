package com.alfred.app.security

import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.os.Build
import android.provider.Settings
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyPermanentlyInvalidatedException
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_STRONG
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_WEAK
import androidx.biometric.BiometricPrompt
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import java.security.KeyStore
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Livello di biometria accettato.
 *  - STRONG (classe 3): impronta e volto 3D. Lo sblocco è legato a una chiave AES nel chip di sicurezza
 *    (Keystore) che si usa solo dopo l'autenticazione e che il sistema invalida se si aggiunge
 *    un'impronta o un volto nel telefono: chi registra la propria impronta sul tuo telefono non apre Alfred.
 *  - WEAK (classe 2): include lo sblocco con il volto tramite fotocamera frontale, presente su molti
 *    telefoni. Più comodo ma meno sicuro (Android non permette di legarlo a una chiave crittografica).
 */
enum class BioLevel(val authenticators: Int) {
    STRONG(BIOMETRIC_STRONG),
    WEAK(BIOMETRIC_WEAK);

    companion object {
        fun of(name: String?) = entries.firstOrNull { it.name == name } ?: STRONG
    }
}

enum class BioStatus { READY, NONE_ENROLLED, NO_HARDWARE, UPDATE_REQUIRED, UNAVAILABLE }

sealed interface BioOutcome {
    data object Success : BioOutcome
    /** L'utente ha scelto il PIN o ha chiuso la richiesta: nessun messaggio da mostrare. */
    data object Cancelled : BioOutcome
    /** Le biometrie del telefono sono cambiate: serve il PIN e una nuova attivazione. */
    data object Invalidated : BioOutcome
    data class Error(val message: String) : BioOutcome
}

object BiometricAuth {
    private const val KEY_ALIAS = "alfred_bio_v1"
    private const val TRANSFORMATION = "AES/GCM/NoPadding"
    private const val PREFS = "alfred_bio"
    private const val K_IV = "iv"
    private const val K_CT = "ct"
    private const val K_DIGEST = "digest"

    fun status(context: Context, level: BioLevel): BioStatus =
        when (BiometricManager.from(context).canAuthenticate(level.authenticators)) {
            BiometricManager.BIOMETRIC_SUCCESS -> BioStatus.READY
            BiometricManager.BIOMETRIC_ERROR_NONE_ENROLLED -> BioStatus.NONE_ENROLLED
            BiometricManager.BIOMETRIC_ERROR_NO_HARDWARE -> BioStatus.NO_HARDWARE
            BiometricManager.BIOMETRIC_ERROR_SECURITY_UPDATE_REQUIRED -> BioStatus.UPDATE_REQUIRED
            else -> BioStatus.UNAVAILABLE
        }

    /** Schermata di sistema per registrare un'impronta o un volto. */
    fun enrollIntent(level: BioLevel): Intent =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            Intent(Settings.ACTION_BIOMETRIC_ENROLL)
                .putExtra(Settings.EXTRA_BIOMETRIC_AUTHENTICATORS_ALLOWED, level.authenticators)
        } else {
            Intent(Settings.ACTION_SECURITY_SETTINGS)
        }

    /**
     * Attivazione: crea la chiave, chiede la biometria e cifra un segreto casuale con la chiave appena
     * sbloccata. Da quel momento ogni sblocco deve riuscire a decifrarlo.
     */
    fun enroll(context: Context, level: BioLevel, title: String, subtitle: String?, onResult: (BioOutcome) -> Unit) {
        val activity = context.findFragmentActivity() ?: return onResult(BioOutcome.Error("Schermata non disponibile"))
        if (level == BioLevel.WEAK) {
            clear(activity)
            return show(activity, level, title, subtitle, null, onResult) { onResult(BioOutcome.Success) }
        }
        val cipher = try {
            Cipher.getInstance(TRANSFORMATION).apply { init(Cipher.ENCRYPT_MODE, createKey()) }
        } catch (e: Exception) {
            return onResult(BioOutcome.Error("Chip di sicurezza non disponibile: ${e.javaClass.simpleName}"))
        }
        show(activity, level, title, subtitle, BiometricPrompt.CryptoObject(cipher), onResult) { result ->
            val c = result.cryptoObject?.cipher ?: return@show onResult(BioOutcome.Error("Autenticazione senza chiave"))
            val secret = ByteArray(32).also { SecureRandom().nextBytes(it) }
            val ct = try { c.doFinal(secret) } catch (e: Exception) {
                return@show onResult(BioOutcome.Error("Cifratura non riuscita"))
            }
            activity.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .putString(K_IV, b64(c.iv)).putString(K_CT, b64(ct)).putString(K_DIGEST, b64(sha256(secret)))
                .apply()
            onResult(BioOutcome.Success)
        }
    }

    /** Sblocco: con STRONG riesce solo se la chiave del Keystore decifra il segreto dopo l'autenticazione. */
    fun unlock(context: Context, level: BioLevel, title: String, subtitle: String?, onResult: (BioOutcome) -> Unit) {
        val activity = context.findFragmentActivity() ?: return onResult(BioOutcome.Error("Schermata non disponibile"))
        if (level == BioLevel.WEAK) {
            return show(activity, level, title, subtitle, null, onResult) { onResult(BioOutcome.Success) }
        }
        val prefs = activity.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val iv = prefs.getString(K_IV, null)?.let(::unb64)
        val ct = prefs.getString(K_CT, null)?.let(::unb64)
        val digest = prefs.getString(K_DIGEST, null)?.let(::unb64)
        val key = runCatching { keyStore().getKey(KEY_ALIAS, null) as? SecretKey }.getOrNull()
        if (iv == null || ct == null || digest == null || key == null) return onResult(BioOutcome.Invalidated)
        val cipher = try {
            Cipher.getInstance(TRANSFORMATION).apply { init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, iv)) }
        } catch (e: KeyPermanentlyInvalidatedException) {
            clear(activity)
            return onResult(BioOutcome.Invalidated)
        } catch (e: Exception) {
            return onResult(BioOutcome.Error("Chip di sicurezza non disponibile: ${e.javaClass.simpleName}"))
        }
        show(activity, level, title, subtitle, BiometricPrompt.CryptoObject(cipher), onResult) { result ->
            val ok = runCatching {
                val plain = result.cryptoObject!!.cipher!!.doFinal(ct)
                MessageDigest.isEqual(sha256(plain), digest)
            }.getOrDefault(false)
            onResult(if (ok) BioOutcome.Success else BioOutcome.Error("Verifica non riuscita: usa il PIN"))
        }
    }

    /** Cancella chiave e segreto (disattivazione o biometrie cambiate). */
    fun clear(context: Context) {
        runCatching { keyStore().deleteEntry(KEY_ALIAS) }
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().clear().apply()
    }

    // ------------------------------------------------------------------

    private fun show(
        activity: FragmentActivity,
        level: BioLevel,
        title: String,
        subtitle: String?,
        crypto: BiometricPrompt.CryptoObject?,
        onResult: (BioOutcome) -> Unit,
        onSuccess: (BiometricPrompt.AuthenticationResult) -> Unit,
    ) {
        val callback = object : BiometricPrompt.AuthenticationCallback() {
            override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) = onSuccess(result)
            override fun onAuthenticationError(errorCode: Int, errString: CharSequence) = onResult(mapError(errorCode, errString))
            // onAuthenticationFailed: dito non riconosciuto, il sistema lascia riprovare da solo
        }
        val prompt = BiometricPrompt(activity, ContextCompat.getMainExecutor(activity), callback)
        val info = BiometricPrompt.PromptInfo.Builder()
            .setTitle(title)
            .apply { subtitle?.let { setSubtitle(it) } }
            .setNegativeButtonText("Usa il PIN")
            .setAllowedAuthenticators(level.authenticators)
            .setConfirmationRequired(false) // con il volto sblocca appena riconosce, senza tocco in più
            .build()
        runCatching { if (crypto != null) prompt.authenticate(info, crypto) else prompt.authenticate(info) }
            .onFailure { onResult(BioOutcome.Error("Impossibile mostrare la richiesta biometrica")) }
    }

    private fun mapError(code: Int, msg: CharSequence): BioOutcome = when (code) {
        BiometricPrompt.ERROR_NEGATIVE_BUTTON, BiometricPrompt.ERROR_USER_CANCELED,
        BiometricPrompt.ERROR_CANCELED -> BioOutcome.Cancelled
        BiometricPrompt.ERROR_LOCKOUT -> BioOutcome.Error("Troppi tentativi con il sensore: usa il PIN o riprova tra poco")
        BiometricPrompt.ERROR_LOCKOUT_PERMANENT ->
            BioOutcome.Error("Sensore bloccato: sblocca una volta il telefono con il suo codice, poi riprova")
        BiometricPrompt.ERROR_NO_BIOMETRICS -> BioOutcome.Error("Nessuna impronta o volto registrato nel telefono")
        BiometricPrompt.ERROR_HW_UNAVAILABLE, BiometricPrompt.ERROR_HW_NOT_PRESENT ->
            BioOutcome.Error("Sensore non disponibile in questo momento")
        else -> BioOutcome.Error(msg.toString())
    }

    private fun keyStore(): KeyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }

    private fun createKey(): SecretKey {
        runCatching { keyStore().deleteEntry(KEY_ALIAS) }
        val spec = KeyGenParameterSpec.Builder(KEY_ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .setUserAuthenticationRequired(true)
            .setInvalidatedByBiometricEnrollment(true)
            .apply {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG) // ogni uso: biometria
                } else {
                    @Suppress("DEPRECATION")
                    setUserAuthenticationValidityDurationSeconds(-1)
                }
            }
            .build()
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
            .apply { init(spec) }.generateKey()
    }

    private fun sha256(b: ByteArray) = MessageDigest.getInstance("SHA-256").digest(b)
    private fun b64(b: ByteArray) = Base64.encodeToString(b, Base64.NO_WRAP)
    private fun unb64(s: String) = Base64.decode(s, Base64.NO_WRAP)
}

tailrec fun Context.findFragmentActivity(): FragmentActivity? = when (this) {
    is FragmentActivity -> this
    is ContextWrapper -> baseContext.findFragmentActivity()
    else -> null
}

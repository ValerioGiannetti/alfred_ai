package com.alfred.app.security

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Log
import java.security.KeyStore
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.KeyGenerator
import javax.crypto.Mac
import javax.crypto.SecretKey
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec

/**
 * Il PIN non viene mai salvato: si salva solo HMAC-SHA256(salt + PIN) calcolato con una chiave
 * che vive nell'Android Keystore e non può essere estratta. Senza il telefono il valore salvato
 * è inutile per indovinare il PIN (un PIN di 4-6 cifre, altrimenti, si troverebbe in pochi secondi).
 * Se il Keystore non è disponibile si ripiega su PBKDF2 con molte iterazioni.
 */
object PinHasher {
    private const val TAG = "PinHasher"
    private const val KEY_ALIAS = "alfred_pin_hmac_v1"
    private const val PBKDF2_ITERATIONS = 150_000

    fun newSalt(): ByteArray = ByteArray(16).also { SecureRandom().nextBytes(it) }

    /** Ritorna (algoritmo, hash). L'algoritmo viene salvato per verificare allo stesso modo. */
    fun hash(pin: String, salt: ByteArray): Pair<String, ByteArray> =
        runCatching { "hmac-ks" to hmac(pin, salt) }
            .getOrElse {
                Log.w(TAG, "Keystore non disponibile, uso PBKDF2", it)
                "pbkdf2" to pbkdf2(pin, salt)
            }

    fun verify(pin: String, salt: ByteArray, algorithm: String, expected: ByteArray): Boolean {
        val actual = runCatching {
            when (algorithm) {
                "hmac-ks" -> hmac(pin, salt)
                else -> pbkdf2(pin, salt)
            }
        }.getOrNull() ?: return false
        return MessageDigest.isEqual(actual, expected) // confronto a tempo costante
    }

    /** Da chiamare quando si disattiva il blocco: la chiave non serve più. */
    fun deleteKey() {
        runCatching { KeyStore.getInstance("AndroidKeyStore").apply { load(null) }.deleteEntry(KEY_ALIAS) }
    }

    private fun hmac(pin: String, salt: ByteArray): ByteArray {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(key())
        mac.update(salt)
        return mac.doFinal(pin.toByteArray(Charsets.UTF_8))
    }

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(KEY_ALIAS, null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_HMAC_SHA256, "AndroidKeyStore")
        gen.init(KeyGenParameterSpec.Builder(KEY_ALIAS, KeyProperties.PURPOSE_SIGN).build())
        return gen.generateKey()
    }

    private fun pbkdf2(pin: String, salt: ByteArray): ByteArray {
        val spec = PBEKeySpec(pin.toCharArray(), salt, PBKDF2_ITERATIONS, 256)
        return try {
            SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
        } finally {
            spec.clearPassword()
        }
    }
}

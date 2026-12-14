package com.alfred.app.contacts

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.provider.ContactsContract
import androidx.core.content.ContextCompat
import kotlinx.serialization.Serializable
import java.text.Normalizer

/**
 * Rubrica del telefono per Alfred (backend contacts.py), solo con «Rubrica per Alfred» acceso.
 *
 * La rubrica intera non lascia mai il telefono:
 *  - [search]: Alfred chiede UN nome («Marco», «mamma») e riceve al massimo 5 contatti (nome, numeri, email);
 *  - [birthdays]: solo nome e data dei compleanni, per il briefing e gli auguri.
 */
object PhoneContacts {
    const val MAX = 5

    fun granted(context: Context) = ContextCompat.checkSelfPermission(
        context, Manifest.permission.READ_CONTACTS) == PackageManager.PERMISSION_GRANTED

    @Serializable
    data class Match(val name: String, val phones: List<String>, val emails: List<String>)

    @Serializable
    data class Birthday(val name: String, val month: Int, val day: Int, val year: Int? = null)

    /** "Niccolò" e "niccolo" sono la stessa persona. */
    private fun norm(s: String) = Normalizer.normalize(s, Normalizer.Form.NFD)
        .replace(Regex("\\p{M}+"), "").lowercase().trim()

    /**
     * Contatti il cui nome contiene la richiesta (tutte le parole, in qualsiasi ordine): prima chi inizia con la
     * richiesta, poi i preferiti, poi gli altri.
     */
    fun search(context: Context, query: String): List<Match> {
        val words = norm(query).split(Regex("\\s+")).filter { it.isNotBlank() }
        if (words.isEmpty()) return emptyList()
        data class Row(val id: Long, val name: String, val starred: Boolean)
        val rows = mutableListOf<Row>()
        context.contentResolver.query(
            ContactsContract.Contacts.CONTENT_URI,
            arrayOf(ContactsContract.Contacts._ID, ContactsContract.Contacts.DISPLAY_NAME_PRIMARY,
                ContactsContract.Contacts.STARRED),
            null, null, null,
        )?.use { c ->
            while (c.moveToNext()) {
                val name = c.getString(1) ?: continue
                val n = norm(name)
                if (words.all { n.contains(it) }) rows += Row(c.getLong(0), name, c.getInt(2) == 1)
            }
        }
        val q = norm(query)
        return rows.sortedWith(compareBy<Row>({ !norm(it.name).startsWith(q) }, { !it.starred }, { it.name }))
            .take(MAX)
            .map { Match(it.name, data(context, it.id, PHONE), data(context, it.id, EMAIL)) }
    }

    private const val PHONE = 0
    private const val EMAIL = 1

    private fun data(context: Context, id: Long, what: Int): List<String> {
        val (uri, col, contactCol) = if (what == PHONE) Triple(
            ContactsContract.CommonDataKinds.Phone.CONTENT_URI, ContactsContract.CommonDataKinds.Phone.NUMBER,
            ContactsContract.CommonDataKinds.Phone.CONTACT_ID)
        else Triple(
            ContactsContract.CommonDataKinds.Email.CONTENT_URI, ContactsContract.CommonDataKinds.Email.ADDRESS,
            ContactsContract.CommonDataKinds.Email.CONTACT_ID)
        val out = linkedSetOf<String>()
        context.contentResolver.query(uri, arrayOf(col), "$contactCol = ?", arrayOf(id.toString()), null)?.use { c ->
            while (c.moveToNext() && out.size < 4) c.getString(0)?.trim()?.takeIf { it.isNotEmpty() }?.let {
                out += if (what == PHONE) it.replace(Regex("[^0-9+ ]"), "") else it
            }
        }
        return out.toList()
    }

    /** Compleanni salvati in rubrica: "1990-12-14" oppure "--12-14" (senza anno). */
    fun birthdays(context: Context): List<Birthday> {
        val out = mutableListOf<Birthday>()
        context.contentResolver.query(
            ContactsContract.Data.CONTENT_URI,
            arrayOf(ContactsContract.Data.DISPLAY_NAME_PRIMARY, ContactsContract.CommonDataKinds.Event.START_DATE),
            "${ContactsContract.Data.MIMETYPE} = ? AND ${ContactsContract.CommonDataKinds.Event.TYPE} = ?",
            arrayOf(ContactsContract.CommonDataKinds.Event.CONTENT_ITEM_TYPE,
                ContactsContract.CommonDataKinds.Event.TYPE_BIRTHDAY.toString()),
            null,
        )?.use { c ->
            val rx = Regex("^(\\d{4}|-)-?(\\d{1,2})-(\\d{1,2})")
            while (c.moveToNext()) {
                val name = c.getString(0) ?: continue
                val m = rx.find(c.getString(1) ?: continue) ?: continue
                val year = m.groupValues[1].toIntOrNull()?.takeIf { it in 1900..2100 }
                out += Birthday(name, m.groupValues[2].toInt(), m.groupValues[3].toInt(), year)
            }
        }
        return out.distinct().take(2000)
    }
}

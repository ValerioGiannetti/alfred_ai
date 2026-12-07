package com.alfred.app.health

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.alfred.app.ui.theme.AlfredTheme

/**
 * Informativa richiesta da Health Connect: si apre dal link "privacy" nella schermata dei permessi
 * (Android 13 e precedenti: ACTION_SHOW_PERMISSIONS_RATIONALE; Android 14+: VIEW_PERMISSION_USAGE).
 */
class HealthRationaleActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            AlfredTheme {
                Surface(Modifier.fillMaxSize()) {
                    Column(
                        Modifier.padding(24.dp).verticalScroll(rememberScrollState()),
                        verticalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        Text("Alfred e i tuoi dati di salute", style = MaterialTheme.typography.titleLarge)
                        Text("Alfred legge da Health Connect passi, calorie attive, battito, battito a riposo e sonno, " +
                            "solo se attivi \"Dati salute per Alfred\" nelle impostazioni.")
                        Text("Al tuo server Alfred arriva solo un riepilogo per giorno (per esempio: 7.200 passi, " +
                            "sonno 6h40, battito a riposo 58). Lo usano gli esperti per i consigli, per esempio un " +
                            "allenamento più leggero dopo una notte corta. I valori sono indicativi, non diagnosi.")
                        Text("Alfred non scrive su Health Connect e non condivide i dati con altri. Spegnendo " +
                            "l'interruttore i riepiloghi vengono cancellati dal server; i permessi si tolgono " +
                            "dalle impostazioni di Health Connect.")
                        Button(onClick = { finish() }) { Text("Ho capito") }
                    }
                }
            }
        }
    }
}

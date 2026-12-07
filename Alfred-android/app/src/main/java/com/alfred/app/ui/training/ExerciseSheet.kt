package com.alfred.app.ui.training

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.FitnessCenter
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.alfred.app.data.ExerciseState
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Divider
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary

/** "Come si fa?": spiegazione di un esercizio del programma, adattata a infortuni e livello del profilo. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ExerciseSheet(state: ExerciseState, onDismiss: () -> Unit) {
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = Color.White,
    ) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp).padding(bottom = 24.dp).navigationBarsPadding(),
        ) {
            when (state) {
                is ExerciseState.Loading -> {
                    Text(state.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    Row(Modifier.padding(vertical = 24.dp), verticalAlignment = Alignment.CenterVertically) {
                        CircularProgressIndicator(color = Orange, modifier = Modifier.size(24.dp), strokeWidth = 2.dp)
                        Spacer(Modifier.width(12.dp))
                        Text("Il personal trainer sta preparando la spiegazione…", color = TextSecondary)
                    }
                }

                is ExerciseState.Failed -> {
                    Text(state.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    Text(state.message, color = Danger, modifier = Modifier.padding(vertical = 16.dp))
                    TextButton(onClick = onDismiss) { Text("Chiudi", color = Orange) }
                }

                is ExerciseState.Ready -> {
                    val x = state.exercise
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Outlined.FitnessCenter, null, tint = Orange)
                        Spacer(Modifier.width(8.dp))
                        Text(x.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    }
                    val sub = listOfNotNull(
                        x.muscles.takeIf { it.isNotEmpty() }?.joinToString(", "),
                        if (x.equipment.isEmpty()) "corpo libero" else x.equipment.joinToString(", "),
                    )
                    Text(sub.joinToString("  ·  "), color = TextSecondary, style = MaterialTheme.typography.bodyMedium,
                        modifier = Modifier.padding(top = 6.dp))

                    if (x.safety.isNotEmpty()) {
                        Spacer(Modifier.height(12.dp))
                        Column(
                            Modifier.fillMaxWidth().background(Color(0xFFFDECEA), MaterialTheme.shapes.medium).padding(12.dp),
                            verticalArrangement = Arrangement.spacedBy(4.dp),
                        ) { x.safety.forEach { Text("⚠️ $it", style = MaterialTheme.typography.bodyMedium) } }
                    }

                    Bullets("Posizione di partenza", x.setup)
                    if (x.steps.isNotEmpty()) {
                        SectionTitle("Esecuzione")
                        x.steps.forEachIndexed { i, step ->
                            Row(Modifier.padding(vertical = 5.dp), verticalAlignment = Alignment.Top) {
                                Box(Modifier.size(24.dp).background(OrangeSoft, CircleShape), contentAlignment = Alignment.Center) {
                                    Text("${i + 1}", color = OrangeDark, fontWeight = FontWeight.Bold,
                                        style = MaterialTheme.typography.labelMedium)
                                }
                                Spacer(Modifier.width(10.dp))
                                Text(step, modifier = Modifier.weight(1f))
                            }
                        }
                    }
                    x.breathing?.let { SectionTitle("Respirazione"); Text(it) }
                    Bullets("Errori da evitare", x.mistakes, mark = "✗")
                    if (x.easier != null || x.harder != null) {
                        SectionTitle("Varianti")
                        x.easier?.let { Text("Più facile: $it", modifier = Modifier.padding(vertical = 2.dp)) }
                        x.harder?.let { Text("Più difficile: $it", modifier = Modifier.padding(vertical = 2.dp)) }
                    }
                    Spacer(Modifier.height(12.dp))
                    Text("Se senti dolore (non fatica), fermati.", color = TextSecondary,
                        style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}

@Composable
private fun Bullets(title: String, items: List<String>, mark: String = "•") {
    if (items.isEmpty()) return
    SectionTitle(title)
    items.forEach { Text("$mark  $it", modifier = Modifier.padding(vertical = 3.dp)) }
}

@Composable
private fun SectionTitle(text: String) {
    Spacer(Modifier.height(16.dp))
    Text(text, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
    HorizontalDivider(Modifier.padding(top = 4.dp, bottom = 6.dp), color = Divider)
}

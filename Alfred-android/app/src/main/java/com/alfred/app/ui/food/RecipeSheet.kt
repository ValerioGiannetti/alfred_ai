package com.alfred.app.ui.food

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
import androidx.compose.material.icons.outlined.RestaurantMenu
import androidx.compose.material.icons.outlined.Timer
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
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.alfred.app.data.RecipeState
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.Divider
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary

/** "Come si fa?": ricetta di un pasto del programma, con gli ingredienti e le grammature del piano. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun RecipeSheet(state: RecipeState, onDismiss: () -> Unit, actions: RecipeActions? = null) {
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
                is RecipeState.Loading -> {
                    Text(state.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    Row(Modifier.padding(vertical = 24.dp), verticalAlignment = Alignment.CenterVertically) {
                        CircularProgressIndicator(color = Orange, modifier = Modifier.size(24.dp), strokeWidth = 2.dp)
                        Spacer(Modifier.width(12.dp))
                        Text("La nutrizionista sta scrivendo la ricetta…", color = TextSecondary)
                    }
                }

                is RecipeState.Failed -> {
                    Text(state.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    Text(state.message, color = Danger, modifier = Modifier.padding(vertical = 16.dp))
                    TextButton(onClick = onDismiss) { Text("Chiudi", color = Orange) }
                }

                is RecipeState.Ready -> {
                    val r = state.recipe
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Outlined.RestaurantMenu, null, tint = Orange)
                        Spacer(Modifier.width(8.dp))
                        Text(r.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    }
                    Row(Modifier.padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                        r.minutes?.let {
                            Icon(Icons.Outlined.Timer, null, tint = TextSecondary, modifier = Modifier.size(16.dp))
                            Text(" $it min  ·  ", color = TextSecondary, style = MaterialTheme.typography.bodyMedium)
                        }
                        Text(if (r.servings == 1) "1 porzione" else "${r.servings} porzioni",
                            color = TextSecondary, style = MaterialTheme.typography.bodyMedium)
                        r.kcal?.let { Text("  ·  ~$it kcal a porzione", color = TextSecondary,
                            style = MaterialTheme.typography.bodyMedium) }
                    }
                    if (actions != null) RecipeActionsRow(r, actions, onDismiss)

                    if (r.ingredients.isNotEmpty()) {
                        SectionTitle("Ingredienti")
                        r.ingredients.forEach { ing ->
                            Row(Modifier.fillMaxWidth().padding(vertical = 3.dp)) {
                                Text("•  ${ing.name}", modifier = Modifier.weight(1f))
                                Text(ing.quantity, color = OrangeDark, fontWeight = FontWeight.SemiBold)
                            }
                        }
                    }

                    if (r.steps.isNotEmpty()) {
                        SectionTitle("Preparazione")
                        r.steps.forEachIndexed { i, step ->
                            Row(Modifier.padding(vertical = 5.dp), verticalAlignment = Alignment.Top) {
                                Box(
                                    Modifier.size(24.dp).background(OrangeSoft, CircleShape),
                                    contentAlignment = Alignment.Center,
                                ) { Text("${i + 1}", color = OrangeDark, fontWeight = FontWeight.Bold,
                                    style = MaterialTheme.typography.labelMedium) }
                                Spacer(Modifier.width(10.dp))
                                Text(step, modifier = Modifier.weight(1f))
                            }
                        }
                    }

                    if (r.tips.isNotEmpty()) {
                        SectionTitle("Consigli")
                        Column(
                            Modifier.fillMaxWidth().background(OrangeSoft, MaterialTheme.shapes.medium).padding(12.dp),
                            verticalArrangement = Arrangement.spacedBy(4.dp),
                        ) { r.tips.forEach { Text("💡 $it", style = MaterialTheme.typography.bodyMedium) } }
                    }
                }
            }
        }
    }
}

@Composable
private fun SectionTitle(text: String) {
    Spacer(Modifier.height(16.dp))
    Text(text, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
    HorizontalDivider(Modifier.padding(top = 4.dp, bottom = 6.dp), color = Divider)
}


/** Azioni del ricettario sulla ricetta aperta (null = nessuna). */
class RecipeActions(
    /** ⭐: salva o toglie dalle salvate (per la ricetta di un pasto del programma: la aggiunge già salvata). */
    val onToggleSave: (() -> Unit)? = null,
    /** Ingredienti che non risultano in dispensa → lista della spesa. */
    val onShopping: (() -> Unit)? = null,
    val onDelete: (() -> Unit)? = null,
)

@Composable
private fun RecipeActionsRow(r: com.alfred.app.net.RecipeData, a: RecipeActions, onDismiss: () -> Unit) {
    // stato locale: il ⭐ risponde subito, poi arriva il ricettario aggiornato dal server
    var saved by remember(r.id, r.saved) { mutableStateOf(r.saved) }
    var confirmDelete by remember { mutableStateOf(false) }
    Row(Modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        a.onToggleSave?.let { toggle ->
            androidx.compose.material3.FilterChip(
                selected = saved, onClick = { saved = !saved; toggle() },
                // ricetta di un pasto del programma: una volta salvata si gestisce dalla sezione Ricette
                enabled = !(r.id == null && saved),
                label = { Text(if (saved) "★ Salvata" else "☆ Salva") },
                colors = androidx.compose.material3.FilterChipDefaults.filterChipColors(
                    selectedContainerColor = Orange, selectedLabelColor = Color.White),
            )
        }
        a.onShopping?.let { shop ->
            androidx.compose.material3.AssistChip(onClick = shop, label = { Text("🛒 Mancanti in spesa") })
        }
        a.onDelete?.let {
            androidx.compose.material3.AssistChip(onClick = { confirmDelete = true }, label = { Text("Elimina", color = Danger) })
        }
    }
    if (r.tags.isNotEmpty()) Text(r.tags.joinToString("  ·  ") { "#$it" }, color = TextSecondary,
        style = MaterialTheme.typography.labelMedium, modifier = Modifier.padding(top = 6.dp))
    if (confirmDelete) androidx.compose.material3.AlertDialog(
        onDismissRequest = { confirmDelete = false },
        title = { Text("Eliminare la ricetta?") },
        text = { Text("Sparisce dal ricettario per tutta la famiglia.") },
        confirmButton = { TextButton(onClick = { confirmDelete = false; a.onDelete?.invoke(); onDismiss() }) {
            Text("Elimina", color = Danger) } },
        dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Annulla") } },
    )
}

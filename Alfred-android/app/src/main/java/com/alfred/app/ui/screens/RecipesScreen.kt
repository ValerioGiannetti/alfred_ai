package com.alfred.app.ui.screens

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.MenuBook
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.data.RecipeState
import com.alfred.app.net.RecipeData
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.food.RecipeActions
import com.alfred.app.ui.food.RecipeSheet
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.TextSecondary

/**
 * Ricettario di famiglia: "Salvate" (⭐, restano) e "Recenti" (proposte dal cuoco negli ultimi giorni, poi spariscono).
 * Ricerca per nome, ingrediente o etichetta; filtro per etichetta.
 */
@Composable
fun RecipesScreen(vm: MainViewModel, padding: PaddingValues) {
    val data by vm.recipes.collectAsStateWithLifecycle()
    var showRecent by rememberSaveable { mutableStateOf(false) }
    var query by rememberSaveable { mutableStateOf("") }
    var tag by rememberSaveable { mutableStateOf<String?>(null) }
    var openId by remember { mutableStateOf<Long?>(null) }
    LaunchedEffect(Unit) { vm.requestRecipes() }

    val d = data
    Column(Modifier.fillMaxSize().padding(padding)) {
        if (d == null) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = Orange) }
            return@Column
        }
        val source = if (showRecent) d.recent else d.saved
        val tags = source.flatMap { it.tags }.groupingBy { it }.eachCount().entries.sortedByDescending { it.value }
            .map { it.key }.take(10)
        val words = query.lowercase().split(" ").filter { it.length > 1 }
        val list = source.filter { r ->
            val hay = (r.title + " " + r.ingredients.joinToString(" ") { it.name } + " " + r.tags.joinToString(" ")).lowercase()
            words.all { it in hay } && (tag == null || tag in r.tags)
        }

        OutlinedTextField(
            query, { query = it }, placeholder = { Text("Cerca per piatto o ingrediente") },
            leadingIcon = { Icon(Icons.Outlined.Search, null) }, singleLine = true,
            shape = RoundedCornerShape(16.dp),
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
        )
        Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf(false to "⭐ Salvate (${d.saved.size})", true to "🕒 Recenti (${d.recent.size})").forEach { (recent, label) ->
                FilterChip(
                    selected = showRecent == recent, onClick = { showRecent = recent; tag = null },
                    label = { Text(label) },
                    colors = FilterChipDefaults.filterChipColors(selectedContainerColor = Orange,
                        selectedLabelColor = Color.White),
                )
            }
        }
        if (tags.isNotEmpty()) LazyRow(
            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 4.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            items(tags) { t ->
                FilterChip(selected = tag == t, onClick = { tag = if (tag == t) null else t }, label = { Text("#$t") })
            }
        }

        if (list.isEmpty()) {
            Column(Modifier.fillMaxWidth().padding(32.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Icon(Icons.Outlined.MenuBook, null, tint = Orange)
                Text(
                    when {
                        query.isNotBlank() || tag != null -> "Nessuna ricetta trovata"
                        showRecent -> "Nessuna proposta negli ultimi ${d.recentDays} giorni.\nChiedi al cuoco \"cosa cucino stasera?\""
                        else -> "Nessuna ricetta salvata.\nApri una ricetta del cuoco o di un pasto del programma e tocca ☆ Salva."
                    },
                    color = TextSecondary, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 8.dp),
                )
            }
        } else LazyColumn(
            contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 6.dp, bottom = 24.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            if (showRecent) item {
                Text("Le proposte restano qui ${d.recentDays} giorni: salva quelle che vuoi tenere.",
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary)
            }
            items(list, key = { it.id ?: it.title.hashCode().toLong() }) { r -> RecipeRow(r) { openId = r.id } }
        }
    }

    // sempre la versione aggiornata dal server (salvata/non salvata, eliminata)
    val open = openId?.let { id -> d?.let { (it.saved + it.recent).firstOrNull { r -> r.id == id } } }
    open?.let { r ->
        val id = r.id ?: return@let
        RecipeSheet(
            RecipeState.Ready(r), onDismiss = { openId = null },
            actions = RecipeActions(
                onToggleSave = { vm.recipeOp(if (r.saved) "unsave" else "save", id) },
                onShopping = { vm.recipeOp("to_shopping", id) },
                onDelete = { vm.recipeOp("delete", id) },
            ),
        )
    }
}

@Composable
private fun RecipeRow(r: RecipeData, onClick: () -> Unit) {
    Card(
        Modifier.fillMaxWidth().clickable(onClick = onClick),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        elevation = CardDefaults.cardElevation(defaultElevation = 1.dp),
        shape = RoundedCornerShape(16.dp),
    ) {
        Column(Modifier.padding(14.dp)) {
            Text(r.title, fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.titleMedium)
            Text(
                listOfNotNull(
                    r.minutes?.let { "$it min" }, r.kcal?.let { "~$it kcal" },
                    "${r.ingredients.size} ingredienti",
                    r.savedBy?.let { "salvata da $it" }, if (r.source == "programma") "dal programma" else null,
                ).joinToString("  ·  "),
                style = MaterialTheme.typography.bodySmall, color = TextSecondary,
            )
            if (r.tags.isNotEmpty()) Text(r.tags.joinToString("  ") { "#$it" }, color = Orange,
                style = MaterialTheme.typography.labelMedium, modifier = Modifier.padding(top = 4.dp))
        }
    }
}

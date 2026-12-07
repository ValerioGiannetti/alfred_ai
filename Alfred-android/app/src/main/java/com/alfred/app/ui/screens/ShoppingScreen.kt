package com.alfred.app.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.DeleteSweep
import androidx.compose.material.icons.outlined.Restaurant
import androidx.compose.material.icons.outlined.ShoppingCart
import androidx.compose.material.icons.outlined.Kitchen
import androidx.compose.material.icons.outlined.SoupKitchen
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.net.Domain
import com.alfred.app.net.ShoppingItem
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeSoft

/**
 * Lista della spesa della famiglia. Ogni modifica (anche fatta a voce o in chat: "aggiungi il latte")
 * arriva subito su tutti i telefoni della famiglia.
 */
@Composable
fun ShoppingScreen(vm: MainViewModel, padding: PaddingValues, onAskAlfred: (String) -> Unit) {
    val items by vm.shopping.collectAsStateWithLifecycle()
    val loading by vm.loading.collectAsStateWithLifecycle()
    val plans by vm.plans.collectAsStateWithLifecycle()
    var text by rememberSaveable { mutableStateOf("") }
    var askPlan by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) { vm.requestShopping() }

    val add = {
        // "latte, uova, pane" → tre articoli
        text.split(",", ";", "\n").map { it.trim() }.filter { it.isNotEmpty() }.forEach { vm.shoppingAdd(it) }
        text = ""
    }

    var tab by rememberSaveable { mutableIntStateOf(0) }
    val pantryCount = vm.pantry.collectAsStateWithLifecycle().value?.size
    Column(Modifier.fillMaxSize().padding(padding)) {
        androidx.compose.material3.TabRow(selectedTabIndex = tab, containerColor = Color.Transparent, contentColor = Orange) {
            androidx.compose.material3.Tab(tab == 0, { tab = 0 }, text = { Text("Lista") })
            androidx.compose.material3.Tab(tab == 1, { tab = 1 }, text = { Text("Dispensa" + (pantryCount?.let { " ($it)" } ?: "")) })
        }
        if (tab == 1) {
            com.alfred.app.ui.pantry.PantryTab(vm, onAskAlfred)
            return@Column
        }
        // ---- aggiungi ----
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            OutlinedTextField(
                value = text,
                onValueChange = { text = it },
                modifier = Modifier.weight(1f),
                placeholder = { Text("Aggiungi… (es. latte, uova)") },
                singleLine = true,
                shape = RoundedCornerShape(14.dp),
                keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Done),
                keyboardActions = KeyboardActions(onDone = { add() }),
            )
            Spacer(Modifier.width(8.dp))
            FilledIconButton(
                onClick = add,
                enabled = text.isNotBlank(),
                colors = IconButtonDefaults.filledIconButtonColors(containerColor = Orange),
            ) { Icon(Icons.Outlined.Add, contentDescription = "Aggiungi") }
        }

        // ---- azioni ----
        val checked = items.orEmpty().count { it.checked }
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 12.dp)
                .horizontalScroll(androidx.compose.foundation.rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            AssistChip(
                onClick = { askPlan = true },
                label = { Text("Dal piano alimentare") },
                leadingIcon = { Icon(Icons.Outlined.Restaurant, null, Modifier.size(18.dp)) },
            )
            // ricette con la dispensa: solo senza dieta in corso (con la dieta si segue il piano)
            if (plans[Domain.NUTRITION] == null) AssistChip(
                onClick = { onAskAlfred("Cosa posso cucinare con quello che ho in dispensa?") },
                label = { Text("Cosa cucino?") },
                leadingIcon = { Icon(Icons.Outlined.SoupKitchen, null, Modifier.size(18.dp)) },
            )
            if (checked > 0) AssistChip(
                onClick = { vm.shoppingDone(); tab = 1 },
                label = { Text("Ho fatto la spesa ($checked)") },
                leadingIcon = { Icon(Icons.Outlined.Kitchen, null, Modifier.size(18.dp)) },
            )
            if (checked > 0) AssistChip(
                onClick = vm::shoppingClearChecked,
                label = { Text("Rimuovi spuntati ($checked)") },
                leadingIcon = { Icon(Icons.Outlined.DeleteSweep, null, Modifier.size(18.dp)) },
            )
        }

        Box(Modifier.fillMaxSize()) {
            val list = items
            when {
                list == null -> CircularProgressIndicator(Modifier.align(Alignment.Center), color = Orange)
                list.isEmpty() -> EmptyShopping(onAskAlfred)
                else -> ShoppingList(
                    list,
                    onToggle = vm::shoppingToggle,
                    onRemove = vm::shoppingRemove,
                )
            }
            if (Domain.SHOPPING in loading && list != null) {
                CircularProgressIndicator(
                    Modifier.align(Alignment.TopCenter).padding(top = 8.dp).size(24.dp),
                    color = Orange, strokeWidth = 2.dp,
                )
            }
        }
    }

    if (askPlan) PlanDaysDialog(
        onDismiss = { askPlan = false },
        onConfirm = { days -> askPlan = false; vm.shoppingFromPlan(days) },
    )
}

@Composable
private fun ShoppingList(items: List<ShoppingItem>, onToggle: (ShoppingItem) -> Unit, onRemove: (ShoppingItem) -> Unit) {
    // il server ordina già: da prendere per reparto, poi i presi
    val toBuy = items.filterNot { it.checked }.groupBy { it.category }
    val taken = items.filter { it.checked }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp)) {
        toBuy.forEach { (category, rows) ->
            item(key = "h-$category") { SectionHeader(category, rows.size) }
            items(rows, key = { it.id }) { ShoppingRow(it, onToggle, onRemove) }
        }
        if (taken.isNotEmpty()) {
            item(key = "h-taken") { SectionHeader("Già presi", taken.size) }
            items(taken, key = { it.id }) { ShoppingRow(it, onToggle, onRemove) }
        }
    }
}

@Composable
private fun SectionHeader(title: String, count: Int) {
    Row(
        Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold, color = Orange)
        Spacer(Modifier.width(6.dp))
        Text("$count", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    HorizontalDivider(Modifier.padding(horizontal = 16.dp))
}

@Composable
private fun ShoppingRow(item: ShoppingItem, onToggle: (ShoppingItem) -> Unit, onRemove: (ShoppingItem) -> Unit) {
    Row(
        Modifier.fillMaxWidth().clickable { onToggle(item) }.padding(start = 4.dp, end = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Checkbox(
            checked = item.checked,
            onCheckedChange = { onToggle(item) },
            colors = CheckboxDefaults.colors(checkedColor = Orange),
        )
        Column(Modifier.weight(1f)) {
            Text(
                item.name,
                style = MaterialTheme.typography.bodyLarge,
                textDecoration = if (item.checked) TextDecoration.LineThrough else null,
                color = if (item.checked) MaterialTheme.colorScheme.onSurfaceVariant else Color.Unspecified,
            )
            val sub = listOfNotNull(item.label.ifBlank { null }, if (item.source == "piano") "dal piano" else null)
            if (sub.isNotEmpty()) Text(
                sub.joinToString(" · "),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        IconButton(onClick = { onRemove(item) }) {
            Icon(Icons.Outlined.Close, contentDescription = "Togli ${item.name}", tint = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun EmptyShopping(onAskAlfred: (String) -> Unit) {
    Column(
        Modifier.fillMaxSize().padding(32.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Box(
            Modifier.size(72.dp).background(OrangeSoft, RoundedCornerShape(36.dp)),
            contentAlignment = Alignment.Center,
        ) { Icon(Icons.Outlined.ShoppingCart, null, tint = Orange, modifier = Modifier.size(36.dp)) }
        Spacer(Modifier.height(16.dp))
        Text("La lista è vuota", style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(4.dp))
        Text(
            "È condivisa con la tua famiglia. Puoi anche dirlo ad Alfred: \"aggiungi il latte alla spesa\".",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Spacer(Modifier.height(16.dp))
        AssistChip(
            onClick = { onAskAlfred("Fammi la lista della spesa per la settimana dal mio piano alimentare") },
            label = { Text("Chiedi ad Alfred") },
            leadingIcon = { Icon(Icons.AutoMirrored.Outlined.Chat, null, Modifier.size(18.dp)) },
        )
    }
}

@Composable
private fun PlanDaysDialog(onDismiss: () -> Unit, onConfirm: (Int) -> Unit) {
    var days by remember { mutableIntStateOf(7) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Spesa dal piano alimentare") },
        text = {
            Column {
                Text("Aggiungo gli ingredienti dei pasti del programma attivo, togliendo quello che c'è già in dispensa.")
                Spacer(Modifier.height(12.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf(3, 7, 14).forEach { d ->
                        androidx.compose.material3.FilterChip(
                            selected = days == d,
                            onClick = { days = d },
                            label = { Text("$d giorni") },
                        )
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = { onConfirm(days) }) { Text("Aggiungi") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Annulla") } },
    )
}

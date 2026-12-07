package com.alfred.app.ui.screens

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.outlined.Apps
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material.icons.outlined.Event
import androidx.compose.material.icons.outlined.Explore
import androidx.compose.material.icons.outlined.Hotel
import androidx.compose.material.icons.outlined.Map
import androidx.compose.material.icons.outlined.Place
import androidx.compose.material.icons.outlined.MyLocation
import androidx.compose.material.icons.outlined.Restaurant
import androidx.compose.material.icons.outlined.RoomService
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.automirrored.outlined.OpenInNew
import com.alfred.app.ui.concierge.BookingFormSheet
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import coil.compose.SubcomposeAsyncImage
import com.alfred.app.net.ConciergeCard
import com.alfred.app.net.ConciergeType
import com.alfred.app.net.Domain
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.components.EmptyState
import com.alfred.app.ui.theme.Divider
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeLight
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Metadati di presentazione per ogni tipo di card. */
private data class TypeInfo(val label: String, val plural: String, val icon: ImageVector, val defaultAction: String)

private fun typeInfo(type: String) = when (type.lowercase(Locale.ROOT)) {
    ConciergeType.HOTEL -> TypeInfo("Hotel", "Hotel", Icons.Outlined.Hotel, "Prenota")
    ConciergeType.RESTAURANT -> TypeInfo("Ristorante", "Ristoranti", Icons.Outlined.Restaurant, "Prenota un tavolo")
    ConciergeType.EVENT -> TypeInfo("Evento", "Eventi", Icons.Outlined.Event, "Biglietti")
    ConciergeType.EXPERIENCE -> TypeInfo("Esperienza", "Esperienze", Icons.Outlined.Explore, "Prenota")
    else -> TypeInfo("Altro", "Altro", Icons.Outlined.RoomService, "Scopri di più")
}

private val TYPE_ORDER = listOf(
    ConciergeType.HOTEL, ConciergeType.RESTAURANT, ConciergeType.EVENT, ConciergeType.EXPERIENCE, ConciergeType.OTHER,
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ConciergeScreen(vm: MainViewModel, padding: PaddingValues, onAskAlfred: (String) -> Unit) {
    val cards by vm.cards.collectAsStateWithLifecycle()
    val loadingSet by vm.loading.collectAsStateWithLifecycle()
    val settings by vm.settings.collectAsStateWithLifecycle()
    val serverCity by vm.conciergeCity.collectAsStateWithLifecycle()
    val loading = Domain.CONCIERGE in loadingSet
    var filter by rememberSaveable { mutableStateOf<String?>(null) }
    var query by rememberSaveable { mutableStateOf("") }
    var editCity by remember { mutableStateOf(false) }
    var bookingCard by remember { mutableStateOf<ConciergeCard?>(null) }
    val here by vm.here.collectAsStateWithLifecycle()
    val useLocation = settings?.conciergeUseLocation ?: true
    val city = serverCity ?: (if (useLocation) here?.city else null) ?: settings?.conciergeCity ?: "Roma"
    val nearMe = useLocation && here?.city != null && city.equals(here?.city, ignoreCase = true)
    fun search() = vm.requestConcierge(type = filter, query = query)

    // posizione: il permesso si chiede qui, alla prima apertura del concierge (precisione approssimativa)
    val context = androidx.compose.ui.platform.LocalContext.current
    val locationPermission = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.RequestPermission(),
    ) { granted -> if (granted) vm.useMyLocation() }
    var askedPermission by rememberSaveable { mutableStateOf(false) }
    LaunchedEffect(useLocation) {
        if (useLocation && !com.alfred.app.location.LocationHelper.hasPermission(context) && !askedPermission) {
            askedPermission = true
            locationPermission.launch(android.Manifest.permission.ACCESS_COARSE_LOCATION)
        }
    }
    fun askLocation() {
        if (com.alfred.app.location.LocationHelper.hasPermission(context)) vm.useMyLocation()
        else locationPermission.launch(android.Manifest.permission.ACCESS_COARSE_LOCATION)
    }

    val types = remember(cards) {
        val present = cards.map { it.type.lowercase(Locale.ROOT) }.toSet()
        TYPE_ORDER.filter { it in present } + (present - TYPE_ORDER.toSet()).sorted()
    }
    val visible = remember(cards, filter) {
        val list = if (filter == null) cards else cards.filter { it.type.equals(filter, ignoreCase = true) }
        // eventi in ordine di data, il resto come arriva dal server
        list.sortedBy { if (it.type == ConciergeType.EVENT) it.startsAt ?: Long.MAX_VALUE else Long.MAX_VALUE }
    }

    PullToRefreshBox(
        isRefreshing = loading,
        onRefresh = { search() },
        modifier = Modifier.fillMaxSize().background(Color.White).padding(padding),
    ) {
        if (cards.isEmpty() && !loading) {
            EmptyState(
                icon = Icons.Outlined.RoomService,
                title = "Nessun suggerimento",
                message = "Il concierge non ha ancora proposte di hotel, ristoranti o eventi. Trascina in basso per aggiornare.",
                actionLabel = "Aggiorna",
                onAction = { search() },
            )
            return@PullToRefreshBox
        }
        LazyColumn(
            contentPadding = PaddingValues(bottom = 24.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
            modifier = Modifier.fillMaxSize(),
        ) {
            item {
                SearchBar(city, nearMe, query, onQuery = { query = it }, onSearch = { search() }, onCity = { editCity = true })
            }
            item {
                LazyRow(
                    contentPadding = PaddingValues(horizontal = 16.dp, vertical = 10.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    item { TypeChip("Tutti", Icons.Outlined.Apps, filter == null, cards.size) { filter = null; if (query.isNotBlank()) search() } }
                    items(types) { t ->
                        val info = typeInfo(t)
                        TypeChip(info.plural, info.icon, filter == t, cards.count { it.type.equals(t, true) }) {
                            filter = if (filter == t) null else t
                        }
                    }
                }
            }
            items(visible, key = { it.id }) { card ->
                ConciergeCardView(card, onAskAlfred, onBook = { bookingCard = it }, Modifier.padding(horizontal = 16.dp))
            }
        }
    }

    if (editCity) CityDialog(
        current = if (nearMe) "" else city,
        onDismiss = { editCity = false },
        onUseLocation = { editCity = false; askLocation() },
    ) { newCity ->
        editCity = false
        vm.setConciergeCity(newCity)
    }
    bookingCard?.let { c ->
        BookingFormSheet(c, onDismiss = { bookingCard = null }) { req ->
            bookingCard = null
            vm.requestBooking(c, req)
        }
    }
}

private val POPULAR_CITIES = listOf("Roma", "Milano", "Firenze", "Napoli", "Venezia", "Torino", "Bologna", "Parigi", "Londra", "Barcellona")

@Composable
private fun SearchBar(city: String, nearMe: Boolean, query: String, onQuery: (String) -> Unit, onSearch: () -> Unit, onCity: () -> Unit) {
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp).padding(top = 12.dp)) {
        Row(
            Modifier.clip(RoundedCornerShape(50)).clickable(onClick = onCity).background(OrangeSoft)
                .padding(horizontal = 14.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(if (nearMe) Icons.Outlined.MyLocation else Icons.Outlined.Place, null, tint = Orange, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(6.dp))
            Text(city, fontWeight = FontWeight.SemiBold, color = OrangeDark)
            if (nearMe) Text(" · qui", style = MaterialTheme.typography.labelMedium, color = OrangeDark)
            Spacer(Modifier.width(4.dp))
            Text("· cambia", style = MaterialTheme.typography.labelMedium, color = TextSecondary)
        }
        Spacer(Modifier.height(10.dp))
        androidx.compose.material3.OutlinedTextField(
            value = query, onValueChange = onQuery,
            placeholder = { Text("Cerca: sushi, spa, jazz, rooftop…") },
            leadingIcon = { Icon(Icons.Outlined.Search, null) },
            singleLine = true,
            keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(imeAction = androidx.compose.ui.text.input.ImeAction.Search),
            keyboardActions = androidx.compose.foundation.text.KeyboardActions(onSearch = { onSearch() }),
            shape = RoundedCornerShape(14.dp),
            modifier = Modifier.fillMaxWidth(),
        )
    }
}

@OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
private fun CityDialog(current: String, onDismiss: () -> Unit, onUseLocation: () -> Unit, onSave: (String) -> Unit) {
    var text by remember { mutableStateOf(current) }
    androidx.compose.material3.AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = Color.White,
        title = { Text("In quale città?") },
        text = {
            Column {
                androidx.compose.material3.OutlinedButton(onClick = onUseLocation, modifier = Modifier.fillMaxWidth()) {
                    Icon(Icons.Outlined.MyLocation, null, tint = Orange, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(8.dp))
                    Text("Usa la mia posizione", color = Orange)
                }
                Spacer(Modifier.height(10.dp))
                androidx.compose.material3.OutlinedTextField(
                    value = text, onValueChange = { text = it }, singleLine = true,
                    label = { Text("Città o zona (es. Val d'Orcia)") }, modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(10.dp))
                androidx.compose.foundation.layout.FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    POPULAR_CITIES.forEach { c ->
                        FilterChip(
                            selected = text.equals(c, true), onClick = { text = c }, label = { Text(c) },
                            colors = FilterChipDefaults.filterChipColors(selectedContainerColor = Orange, selectedLabelColor = Color.White),
                        )
                    }
                }
            }
        },
        confirmButton = {
            androidx.compose.material3.TextButton(onClick = { onSave(text) }, enabled = text.isNotBlank()) {
                Text("Cerca qui", color = Orange)
            }
        },
        dismissButton = { androidx.compose.material3.TextButton(onClick = onDismiss) { Text("Annulla", color = TextSecondary) } },
    )
}

@Composable
private fun TypeChip(label: String, icon: ImageVector, selected: Boolean, count: Int, onClick: () -> Unit) {
    FilterChip(
        selected = selected,
        onClick = onClick,
        label = { Text("$label  $count") },
        leadingIcon = { Icon(icon, null, modifier = Modifier.size(18.dp)) },
        colors = FilterChipDefaults.filterChipColors(
            selectedContainerColor = Orange,
            selectedLabelColor = Color.White,
            selectedLeadingIconColor = Color.White,
            containerColor = Color.White,
            iconColor = Orange,
        ),
    )
}

@Composable
private fun ConciergeCardView(
    card: ConciergeCard,
    onAskAlfred: (String) -> Unit,
    onBook: (ConciergeCard) -> Unit,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val info = typeInfo(card.type)
    val isEvent = card.type == ConciergeType.EVENT

    fun open(uri: Uri, action: String = Intent.ACTION_VIEW) {
        runCatching { context.startActivity(Intent(action, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
    }
    val mapUri: Uri? = when {
        card.lat != null && card.lng != null ->
            Uri.parse("geo:${card.lat},${card.lng}?q=${card.lat},${card.lng}(${Uri.encode(card.title)})")
        !card.address.isNullOrBlank() -> Uri.parse("geo:0,0?q=${Uri.encode(card.address)}")
        else -> null
    }

    Card(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = Color.White),
        border = BorderStroke(1.dp, Divider),
        elevation = CardDefaults.cardElevation(defaultElevation = 1.dp),
    ) {
        // ---------- immagine + badge ----------
        Box(Modifier.fillMaxWidth().aspectRatio(16f / 9f)) {
            if (card.imageUrl != null) {
                SubcomposeAsyncImage(
                    model = card.imageUrl,
                    contentDescription = card.title,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier.fillMaxSize(),
                    loading = { ImagePlaceholder(info.icon) },
                    error = { ImagePlaceholder(info.icon) },
                )
            } else {
                ImagePlaceholder(info.icon)
            }
            Surface(
                shape = RoundedCornerShape(50),
                color = Color.White.copy(alpha = 0.94f),
                modifier = Modifier.padding(12.dp).align(Alignment.TopStart),
            ) {
                Row(Modifier.padding(horizontal = 10.dp, vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(info.icon, null, tint = Orange, modifier = Modifier.size(14.dp))
                    Spacer(Modifier.width(4.dp))
                    Text(
                        listOfNotNull(info.label, card.category).joinToString(" · "),
                        style = MaterialTheme.typography.labelMedium, color = OrangeDark, fontWeight = FontWeight.SemiBold,
                    )
                }
            }
            if (isEvent && card.startsAt != null) {
                EventDateBadge(card.startsAt, Modifier.padding(12.dp).align(Alignment.TopEnd))
            }
        }

        Column(Modifier.padding(16.dp)) {
            Text(card.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            MetaLine(card)
            card.subtitle?.let {
                Text(it, style = MaterialTheme.typography.bodyMedium, color = Orange, fontWeight = FontWeight.Medium)
            }
            card.description?.let {
                Spacer(Modifier.height(6.dp))
                Text(
                    it, style = MaterialTheme.typography.bodyMedium, color = TextSecondary,
                    maxLines = 3, overflow = TextOverflow.Ellipsis,
                )
            }
            val place = card.venue ?: card.address
            if (place != null) {
                Spacer(Modifier.height(8.dp))
                Row(
                    Modifier.clip(RoundedCornerShape(8.dp)).clickable(enabled = mapUri != null) { mapUri?.let { open(it) } },
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(Icons.Outlined.Place, null, tint = Orange, modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(4.dp))
                    Text(
                        listOfNotNull(card.venue, card.address.takeIf { card.venue != null }).joinToString(" · ")
                            .ifBlank { place },
                        style = MaterialTheme.typography.bodySmall, color = TextSecondary,
                        maxLines = 2, overflow = TextOverflow.Ellipsis,
                    )
                }
            }
            if (card.tags.isNotEmpty()) {
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    card.tags.take(4).forEach { tag ->
                        Surface(shape = RoundedCornerShape(50), color = OrangeSoft) {
                            Text(
                                tag, modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
                                style = MaterialTheme.typography.labelSmall, color = OrangeDark,
                            )
                        }
                    }
                }
            }

            // ---------- azioni ----------
            Spacer(Modifier.height(12.dp))
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (card.bookable) {
                    Button(
                        onClick = { onBook(card) },
                        colors = ButtonDefaults.buttonColors(containerColor = Orange, contentColor = Color.White),
                        shape = RoundedCornerShape(12.dp),
                        modifier = Modifier.weight(1f),
                    ) { Text(info.defaultAction, maxLines = 1) }
                } else if (card.actionUrl != null) {
                    Button(
                        onClick = { open(Uri.parse(card.actionUrl)) },
                        colors = ButtonDefaults.buttonColors(containerColor = Orange, contentColor = Color.White),
                        shape = RoundedCornerShape(12.dp),
                        modifier = Modifier.weight(1f),
                    ) { Text(card.actionLabel ?: info.defaultAction, maxLines = 1) }
                } else {
                    Spacer(Modifier.weight(1f))
                }
                if (card.bookable && card.actionUrl != null) {
                    RoundAction(Icons.AutoMirrored.Outlined.OpenInNew, card.actionLabel ?: "Apri") { open(Uri.parse(card.actionUrl)) }
                }
                card.phone?.let { phone ->
                    RoundAction(Icons.Outlined.Call, "Chiama") { open(Uri.parse("tel:$phone"), Intent.ACTION_DIAL) }
                }
                mapUri?.let { uri -> RoundAction(Icons.Outlined.Map, "Mappa") { open(uri) } }
                RoundAction(Icons.AutoMirrored.Outlined.Chat, "Chiedi ad Alfred") {
                    onAskAlfred(askText(card, info))
                }
            }
            card.attribution?.let {
                Spacer(Modifier.height(8.dp))
                Text(it, style = MaterialTheme.typography.labelSmall, color = TextSecondary)
            }
        }
    }
}

/** Riga di dettagli specifica per tipo. */
@Composable
private fun MetaLine(card: ConciergeCard) {
    val parts = mutableListOf<String>()
    when (card.type) {
        ConciergeType.HOTEL -> card.price?.let(parts::add)
        ConciergeType.RESTAURANT -> {
            card.cuisine?.let(parts::add)
            card.price?.let(parts::add)
        }
        ConciergeType.EVENT -> card.startsAt?.let { start ->
            val day = SimpleDateFormat("EEE d MMM", Locale.ITALY).format(Date(start))
            val from = SimpleDateFormat("HH:mm", Locale.ITALY).format(Date(start))
            val to = card.endsAt?.let { " – " + SimpleDateFormat("HH:mm", Locale.ITALY).format(Date(it)) } ?: ""
            parts += "$day · $from$to"
            card.price?.let(parts::add)
        }
        else -> card.price?.let(parts::add)
    }
    if (parts.isEmpty() && card.rating == null) return
    Spacer(Modifier.height(2.dp))
    Row(verticalAlignment = Alignment.CenterVertically) {
        card.rating?.let { r ->
            if (card.type == ConciergeType.HOTEL) {
                // stelle dell'hotel
                repeat(r.toInt().coerceIn(0, 5)) {
                    Icon(Icons.Filled.Star, null, tint = Orange, modifier = Modifier.size(14.dp))
                }
            } else {
                Icon(Icons.Filled.Star, null, tint = Orange, modifier = Modifier.size(14.dp))
                Text(" ${"%.1f".format(r)}", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
            }
            if (parts.isNotEmpty()) Text("  ·  ", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
        }
        if (card.type == ConciergeType.EVENT && parts.isNotEmpty()) {
            Icon(Icons.Outlined.Schedule, null, tint = TextSecondary, modifier = Modifier.size(14.dp))
            Spacer(Modifier.width(4.dp))
        }
        Text(parts.joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = TextSecondary)
    }
}

@Composable
private fun EventDateBadge(startsAt: Long, modifier: Modifier = Modifier) {
    val d = Date(startsAt)
    Surface(shape = RoundedCornerShape(12.dp), color = Color.White, shadowElevation = 2.dp, modifier = modifier) {
        Column(
            Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(
                SimpleDateFormat("MMM", Locale.ITALY).format(d).uppercase(Locale.ITALY),
                style = MaterialTheme.typography.labelSmall, color = Orange, fontWeight = FontWeight.Bold,
            )
            Text(
                SimpleDateFormat("d", Locale.ITALY).format(d),
                style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold,
            )
        }
    }
}

@Composable
private fun RoundAction(icon: ImageVector, description: String, onClick: () -> Unit) {
    FilledTonalIconButton(
        onClick = onClick,
        colors = IconButtonDefaults.filledTonalIconButtonColors(containerColor = OrangeSoft, contentColor = OrangeDark),
        modifier = Modifier.size(44.dp).clip(CircleShape),
    ) { Icon(icon, contentDescription = description) }
}

@Composable
private fun ImagePlaceholder(icon: ImageVector) {
    Box(
        Modifier.fillMaxSize().background(Brush.linearGradient(listOf(OrangeLight, OrangeSoft))),
        contentAlignment = Alignment.Center,
    ) {
        Icon(icon, null, tint = Orange, modifier = Modifier.size(48.dp))
    }
}

/** Messaggio pronto per la chat: il concierge capisce di quale card si parla. */
private fun askText(card: ConciergeCard, info: TypeInfo): String = when (card.type) {
    ConciergeType.HOTEL -> "Concierge, vorrei prenotare all'hotel ${card.title}. Quali disponibilità ci sono?"
    ConciergeType.RESTAURANT -> "Concierge, puoi prenotarmi un tavolo da ${card.title}?"
    ConciergeType.EVENT -> "Concierge, vorrei partecipare a \"${card.title}\". Mi trovi i biglietti?"
    else -> "Concierge, dimmi di più su \"${card.title}\" (${info.label.lowercase(Locale.ITALY)})."
} + " [card:${card.id}]"

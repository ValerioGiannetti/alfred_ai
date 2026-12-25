package com.alfred.app.ui

import android.Manifest
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.MicOff
import androidx.compose.material.icons.outlined.FitnessCenter
import androidx.compose.material.icons.outlined.Restaurant
import androidx.compose.material.icons.outlined.RoomService
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.NavigationDrawerItem
import androidx.compose.material3.NavigationDrawerItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.material3.rememberDrawerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import com.alfred.app.net.ConnectionState
import com.alfred.app.net.Domain
import com.alfred.app.ui.components.Avatar
import com.alfred.app.ui.components.PlanProposalDialog
import com.alfred.app.voice.Notifications
import com.alfred.app.ui.screens.ChatScreen
import com.alfred.app.ui.screens.ConciergeScreen
import com.alfred.app.ui.screens.PlanScreen
import com.alfred.app.ui.screens.SettingsScreen
import androidx.compose.material.icons.outlined.ShoppingCart
import androidx.compose.material.icons.outlined.Badge
import androidx.compose.material.icons.outlined.Build
import androidx.compose.material.icons.outlined.BusinessCenter
import androidx.compose.material.icons.outlined.Storefront
import androidx.compose.material.icons.outlined.Flag
import androidx.compose.material.icons.outlined.TravelExplore
import androidx.compose.material.icons.outlined.EditNote
import androidx.compose.material.icons.outlined.MenuBook
import androidx.compose.material.icons.outlined.Insights
import androidx.compose.material.icons.outlined.Luggage
import androidx.compose.material.icons.outlined.School
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import com.alfred.app.voice.ListenState
import com.alfred.app.voice.ListenerController
import kotlinx.coroutines.launch

/** Sezioni della barra laterale: tengono il menu corto e leggibile. */
enum class DestGroup(val title: String?) {
    Top(null), Health("Salute"), Home("Casa e famiglia"), Knowledge("Sapere e progetti"), Bottom(null),
}

enum class Dest(val route: String, val label: String, val icon: ImageVector, val group: DestGroup) {
    Chat("chat", "Chat", Icons.AutoMirrored.Outlined.Chat, DestGroup.Top),
    Nutrition("nutrition", "Nutrizionista", Icons.Outlined.Restaurant, DestGroup.Health),
    Trainer("trainer", "Personal Trainer", Icons.Outlined.FitnessCenter, DestGroup.Health),
    Reports("reports", "Resoconti", Icons.Outlined.Insights, DestGroup.Health),
    Shopping("shopping", "Spesa", Icons.Outlined.ShoppingCart, DestGroup.Home),
    Recipes("recipes", "Ricette", Icons.Outlined.MenuBook, DestGroup.Home),
    Concierge("concierge", "Concierge", Icons.Outlined.RoomService, DestGroup.Home),
    Trips("trips", "Viaggi", Icons.Outlined.Luggage, DestGroup.Home),
    Documents("documents", "Documenti", Icons.Outlined.Badge, DestGroup.Home),
    Study("study", "Studio", Icons.Outlined.School, DestGroup.Knowledge),
    Projects("projects", "Officina", Icons.Outlined.Build, DestGroup.Knowledge),
    Research("research", "Ricerche", Icons.Outlined.TravelExplore, DestGroup.Knowledge),
    Business("business", "Business", Icons.Outlined.BusinessCenter, DestGroup.Knowledge),
    Leads("leads", "Clienti", Icons.Outlined.Storefront, DestGroup.Knowledge),
    Goals("goals", "Obiettivi", Icons.Outlined.Flag, DestGroup.Knowledge),
    Settings("settings", "Impostazioni", Icons.Outlined.Settings, DestGroup.Bottom),
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AlfredRoot(vm: MainViewModel, deepLink: String? = null, onDeepLinkHandled: () -> Unit = {}) {
    val context = LocalContext.current
    val nav = rememberNavController()
    val drawerState = rememberDrawerState(DrawerValue.Closed)
    val scope = rememberCoroutineScope()
    val snackbar = remember { SnackbarHostState() }

    val settings by vm.settings.collectAsStateWithLifecycle()
    val connection by vm.connection.collectAsStateWithLifecycle()
    val listen by vm.listenState.collectAsStateWithLifecycle()
    val typing by vm.typing.collectAsStateWithLifecycle()

    val backStack by nav.currentBackStackEntryAsState()
    val current = Dest.entries.firstOrNull { it.route == backStack?.destination?.route } ?: Dest.Chat

    // ---- Permessi microfono/notifiche ----
    val pttAfterGrant = remember { booleanArrayOf(false) }
    val permLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { result ->
        val mic = result[Manifest.permission.RECORD_AUDIO] == true || ListenerController.hasMicPermission(context)
        if (!mic) {
            vm.setAlwaysListening(false)
            scope.launch { snackbar.showSnackbar("Serve il permesso del microfono per usare Alfred a voce") }
        } else if (pttAfterGrant[0]) {
            ListenerController.pushToTalk(context)
        } else if (vm.settings.value?.alwaysListening == true) {
            ListenerController.start(context)
        }
        pttAfterGrant[0] = false
    }
    val perms = remember {
        buildList {
            add(Manifest.permission.RECORD_AUDIO)
            if (Build.VERSION.SDK_INT >= 33) add(Manifest.permission.POST_NOTIFICATIONS)
        }.toTypedArray()
    }

    val alwaysListening = settings?.alwaysListening
    LaunchedEffect(alwaysListening) {
        when (alwaysListening) {
            true -> if (ListenerController.hasMicPermission(context)) ListenerController.start(context)
                    else permLauncher.launch(perms)
            false -> ListenerController.stop(context)
            null -> Unit // impostazioni non ancora caricate
        }
    }

    LaunchedEffect(Unit) { vm.errors.collect { snackbar.showSnackbar(it) } }

    // ascolto attivo nelle impostazioni ma la voce è in errore (o non è ripartita): avviso con «Riattiva»
    LaunchedEffect(alwaysListening, listen) {
        if (alwaysListening != true || listen !in setOf(ListenState.ERROR, ListenState.OFF)) return@LaunchedEffect
        kotlinx.coroutines.delay(if (listen == ListenState.OFF) 6_000 else 1_000)
        val r = snackbar.showSnackbar("L'ascolto di «Alfred» è spento", actionLabel = "Riattiva",
            duration = androidx.compose.material3.SnackbarDuration.Long)
        if (r == androidx.compose.material3.SnackbarResult.ActionPerformed && ListenerController.hasMicPermission(context))
            ListenerController.start(context)
    }
    // nuova conversazione: svuota la chat (qui e sul server); profilo, ricordi e programmi restano
    var confirmClear by remember { mutableStateOf(false) }
    if (confirmClear) androidx.compose.material3.AlertDialog(
        onDismissRequest = { confirmClear = false },
        title = { androidx.compose.material3.Text("Nuova conversazione?") },
        text = { androidx.compose.material3.Text(
            "La chat si svuota e Alfred non vede più questi messaggi. Profilo, ricordi, programmi, spesa e " +
                "ricette restano come sono.") },
        confirmButton = { androidx.compose.material3.TextButton(onClick = { confirmClear = false; vm.clearChat() }) {
            androidx.compose.material3.Text("Svuota") } },
        dismissButton = { androidx.compose.material3.TextButton(onClick = { confirmClear = false }) {
            androidx.compose.material3.Text("Annulla") } },
    )
    // avviso calorie: un pasto ha fatto superare l'obiettivo del giorno
    var kcalAlert by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) { vm.kcalAlerts.collect { kcalAlert = it } }
    kcalAlert?.let { text ->
        androidx.compose.material3.AlertDialog(
            onDismissRequest = { kcalAlert = null },
            icon = { androidx.compose.material3.Text("🍽️") },
            title = { androidx.compose.material3.Text("Obiettivo di calorie superato") },
            text = { androidx.compose.material3.Text(text) },
            confirmButton = { androidx.compose.material3.TextButton(onClick = { kcalAlert = null }) {
                androidx.compose.material3.Text("Ok") } },
        )
    }

    // Posizione: chiesta una volta all'avvio (meteo del briefing e concierge "qui vicino")
    val appSettings by vm.settings.collectAsStateWithLifecycle()
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val locationLauncher = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.RequestMultiplePermissions()
    ) { res -> vm.locationAsked(res.values.any { it }) }
    LaunchedEffect(appSettings?.shareLocation, appSettings?.locationAsked) {
        val s = appSettings ?: return@LaunchedEffect
        if (s.shareLocation && !s.locationAsked && !com.alfred.app.location.LocationHelper.hasPermission(ctx)) {
            locationLauncher.launch(arrayOf(android.Manifest.permission.ACCESS_COARSE_LOCATION))
        }
    }

    val navigateTo: (Dest) -> Unit = { dest ->
        if (dest != current) nav.navigate(dest.route) {
            popUpTo(Dest.Chat.route) { saveState = true }
            launchSingleTop = true
            restoreState = true
        }
    }

    // Tocco su una notifica → apri la schermata giusta
    LaunchedEffect(deepLink) {
        if (deepLink == "food_scan") {   // "Hai mangiato? → Altro": foto del piatto
            navigateTo(Dest.Nutrition)
            vm.requestFoodScanner()
            onDeepLinkHandled()
            return@LaunchedEffect
        }
        val dest = Dest.entries.firstOrNull { it.route == deepLink } ?: return@LaunchedEffect
        navigateTo(dest)
        onDeepLinkHandled()
    }

    // ---- Prenotazioni del concierge (anche se richieste in chat o a voce): conferma sempre qui ----
    val booking by vm.booking.collectAsStateWithLifecycle()
    booking?.let { flow ->
        com.alfred.app.ui.concierge.BookingFlowDialog(
            flow = flow,
            onConfirm = vm::confirmBooking,
            onCancel = vm::cancelBooking,
            onDismiss = vm::dismissBooking,
        )
    }

    // ---- Eventi in calendario ed email (Agenda, Comunicazioni): conferma sempre qui ----
    val action by vm.action.collectAsStateWithLifecycle()
    val actionWaiting by vm.actionWaiting.collectAsStateWithLifecycle()
    action?.let { flow ->
        com.alfred.app.ui.components.ActionFlowDialog(
            flow = flow,
            waiting = actionWaiting,
            onConfirm = vm::confirmAction,
            onCancel = vm::cancelAction,
            onDismiss = vm::dismissAction,
        )
    }

    // ---- Collegamento Google: il server manda l'URL di consenso, si apre nel browser ----
    val rootContext = androidx.compose.ui.platform.LocalContext.current
    LaunchedEffect(Unit) {
        vm.googleAuthUrls.collect { url ->
            runCatching {
                rootContext.startActivity(
                    android.content.Intent(android.content.Intent.ACTION_VIEW, android.net.Uri.parse(url))
                        .addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
                )
            }
        }
    }

    // ---- Nuovo programma proposto dagli agent: chiedi conferma ----
    val proposals by vm.proposals.collectAsStateWithLifecycle()
    var snoozed by remember { mutableStateOf(setOf<String>()) }
    val pending = proposals.values.firstOrNull { (it.id ?: "") !in snoozed }
    // Se sei già sulla schermata del piano, la conferma è nel banner: niente dialog
    val onPlanScreen = pending != null && current.route == Notifications.routeFor(pending.domain)
    if (pending != null && !onPlanScreen) {
        PlanProposalDialog(
            plan = pending,
            onConfirm = { vm.confirmPlan(pending.domain) },
            onReject = { vm.rejectPlan(pending.domain) },
            onPreview = {
                snoozed = snoozed + (pending.id ?: "")
                Dest.entries.firstOrNull { it.route == Notifications.routeFor(pending.domain) }?.let(navigateTo)
            },
            onLater = { snoozed = snoozed + (pending.id ?: "") },
        )
    }

    val onPushToTalk: () -> Unit = {
        if (ListenerController.hasMicPermission(context)) ListenerController.pushToTalk(context)
        else { pttAfterGrant[0] = true; permLauncher.launch(perms) }
    }

    ModalNavigationDrawer(
        drawerState = drawerState,
        drawerContent = {
            AlfredDrawer(current = current, connection = connection, listen = listen) { dest ->
                scope.launch { drawerState.close() }
                navigateTo(dest)
            }
        },
    ) {
        Scaffold(
            snackbarHost = { SnackbarHost(snackbar) },
            topBar = {
                TopAppBar(
                    navigationIcon = {
                        IconButton(onClick = { scope.launch { drawerState.open() } }) {
                            Icon(Icons.Default.Menu, contentDescription = "Menu")
                        }
                    },
                    title = {
                        if (current == Dest.Chat) ChatHeader(connection, typing, listen)
                        else Text(current.label, fontWeight = FontWeight.SemiBold)
                    },
                    actions = {
                        if (current == Dest.Chat) IconButton(onClick = { confirmClear = true }) {
                            Icon(Icons.Outlined.EditNote, contentDescription = "Nuova conversazione")
                        }
                        ListenToggle(listen, alwaysListening == true) {
                            vm.setAlwaysListening(alwaysListening != true)
                        }
                    },
                    colors = TopAppBarDefaults.topAppBarColors(
                        containerColor = Orange,
                        titleContentColor = Color.White,
                        navigationIconContentColor = Color.White,
                        actionIconContentColor = Color.White,
                    ),
                )
            },
        ) { padding ->
            NavHost(nav, startDestination = Dest.Chat.route) {
                composable(Dest.Chat.route) {
                    ChatScreen(vm, padding, onPushToTalk)
                }
                composable(Dest.Nutrition.route) {
                    PlanScreen(vm, Domain.NUTRITION, padding)
                }
                composable(Dest.Trainer.route) {
                    PlanScreen(vm, Domain.TRAINING, padding)
                }
                composable(Dest.Concierge.route) {
                    ConciergeScreen(vm, padding, onAskAlfred = { text ->
                        vm.sendChat(text)
                        navigateTo(Dest.Chat)
                    })
                }
                composable(Dest.Shopping.route) {
                    com.alfred.app.ui.screens.ShoppingScreen(vm, padding, onAskAlfred = { text ->
                        vm.sendChat(text)
                        navigateTo(Dest.Chat)
                    })
                }
                composable(Dest.Study.route) {
                    com.alfred.app.ui.screens.StudyScreen(vm, padding, onAskAlfred = { text ->
                        vm.sendChat(text)
                        navigateTo(Dest.Chat)
                    })
                }
                composable(Dest.Projects.route) {
                    com.alfred.app.ui.screens.ProjectsScreen(vm, padding, onAskAlfred = { text ->
                        vm.sendChat(text)
                        navigateTo(Dest.Chat)
                    })
                }
                composable(Dest.Research.route) {
                    com.alfred.app.ui.screens.ResearchScreen(vm, padding, onAskAlfred = { text ->
                        vm.sendChat(text)
                        navigateTo(Dest.Chat)
                    })
                }
                composable(Dest.Business.route) {
                    com.alfred.app.ui.screens.BusinessScreen(vm, padding, onAskAlfred = { text ->
                        vm.sendChat(text)
                        navigateTo(Dest.Chat)
                    })
                }
                composable(Dest.Leads.route) {
                    com.alfred.app.ui.screens.LeadsScreen(vm, padding, onAskAlfred = { text ->
                        vm.sendChat(text)
                        navigateTo(Dest.Chat)
                    })
                }
                composable(Dest.Goals.route) {
                    com.alfred.app.ui.screens.GoalsScreen(vm, padding, onAskAlfred = { text ->
                        vm.sendChat(text)
                        navigateTo(Dest.Chat)
                    })
                }
                composable(Dest.Reports.route) {
                    com.alfred.app.ui.screens.ReportsScreen(vm, padding)
                }
                composable(Dest.Recipes.route) {
                    com.alfred.app.ui.screens.RecipesScreen(vm, padding)
                }
                composable(Dest.Documents.route) {
                    com.alfred.app.ui.screens.DocumentsScreen(vm, padding)
                }
                composable(Dest.Trips.route) {
                    com.alfred.app.ui.screens.TripsScreen(vm, padding, onAskAlfred = { text ->
                        vm.sendChat(text)
                        navigateTo(Dest.Chat)
                    })
                }
                composable(Dest.Settings.route) {
                    SettingsScreen(vm, padding)
                }
            }
        }
    }
}

@Composable
private fun ChatHeader(connection: ConnectionState, typing: String?, listen: ListenState) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Avatar("A", size = 38, background = Color.White, foreground = Orange)
        Spacer(Modifier.width(10.dp))
        Column {
            Text("Alfred", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            val subtitle = when {
                typing != null -> if (typing == "Alfred") "sta scrivendo…" else "$typing sta scrivendo…"
                listen == ListenState.COMMAND -> "ti sta ascoltando…"
                connection == ConnectionState.CONNECTED -> "online"
                connection == ConnectionState.CONNECTING -> "connessione…"
                else -> "offline"
            }
            Text(subtitle, style = MaterialTheme.typography.bodySmall, color = Color.White.copy(alpha = 0.85f))
        }
    }
}

@Composable
private fun ListenToggle(listen: ListenState, enabled: Boolean, onClick: () -> Unit) {
    val pulse = rememberInfiniteTransition(label = "pulse")
    val a by pulse.animateFloat(
        initialValue = 1f, targetValue = 0.35f,
        animationSpec = infiniteRepeatable(tween(600), RepeatMode.Reverse), label = "a",
    )
    IconButton(onClick = onClick) {
        Icon(
            imageVector = if (enabled) Icons.Default.Mic else Icons.Default.MicOff,
            contentDescription = if (enabled) "Disattiva ascolto Alfred" else "Attiva ascolto Alfred",
            modifier = Modifier.alpha(
                when (listen) {
                    ListenState.COMMAND, ListenState.LOADING, ListenState.ENROLLING, ListenState.TESTING -> a
                    else -> if (enabled) 1f else 0.7f
                }
            ),
        )
    }
}

@Composable
private fun AlfredDrawer(
    current: Dest,
    connection: ConnectionState,
    listen: ListenState,
    onSelect: (Dest) -> Unit,
) {
    ModalDrawerSheet(drawerContainerColor = Color.White) {
        // intestazione compatta: avatar e stato sulla stessa riga
        Row(
            Modifier
                .fillMaxWidth()
                .background(Brush.linearGradient(listOf(Orange, OrangeDark)))
                .statusBarsPadding()
                .padding(horizontal = 16.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Avatar("A", size = 40, background = Color.White, foreground = Orange)
            Spacer(Modifier.width(12.dp))
            Column {
                Text("Alfred", color = Color.White, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    val (dot, label) = when (connection) {
                        ConnectionState.CONNECTED -> Color(0xFFB9F6CA) to "Connesso"
                        ConnectionState.CONNECTING -> Color(0xFFFFF59D) to "Connessione…"
                        ConnectionState.DISCONNECTED -> Color(0xFFFFCDD2) to "Non connesso"
                    }
                    Box(Modifier.size(7.dp).clip(CircleShape).background(dot))
                    Spacer(Modifier.width(5.dp))
                    Text(
                        label + " · " + when (listen) {
                            ListenState.OFF -> "voce spenta"
                            ListenState.LOADING -> "carico la voce…"
                            ListenState.WAKE -> "di' \"Alfred\""
                            ListenState.COMMAND -> "ti ascolto…"
                            ListenState.SPEAKING -> "sto parlando…"
                            ListenState.ENROLLING -> "registro la voce…"
                            ListenState.TESTING -> "prova voce"
                            ListenState.ERROR -> "errore voce"
                        },
                        color = Color.White.copy(alpha = 0.9f),
                        style = MaterialTheme.typography.bodySmall,
                        maxLines = 1,
                    )
                }
            }
        }
        // voci scorrevoli, raggruppate per sezione
        Column(
            Modifier
                .weight(1f)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 12.dp, vertical = 6.dp),
        ) {
            Dest.entries.filter { it.group != DestGroup.Bottom }.groupBy { it.group }.forEach { (group, items) ->
                group.title?.let {
                    Text(
                        it.uppercase(),
                        style = MaterialTheme.typography.labelSmall,
                        color = TextSecondary,
                        modifier = Modifier.padding(start = 16.dp, top = 10.dp, bottom = 2.dp),
                    )
                }
                items.forEach { d -> DrawerEntry(d, current, onSelect) }
            }
        }
        // Impostazioni sempre visibili in fondo
        HorizontalDivider()
        Column(Modifier.padding(horizontal = 12.dp, vertical = 6.dp).navigationBarsPadding()) {
            Dest.entries.filter { it.group == DestGroup.Bottom }.forEach { d -> DrawerEntry(d, current, onSelect) }
        }
    }
}

@Composable
private fun DrawerEntry(d: Dest, current: Dest, onSelect: (Dest) -> Unit) {
    NavigationDrawerItem(
        label = { Text(d.label, fontWeight = if (d == current) FontWeight.SemiBold else FontWeight.Normal) },
        icon = { Icon(d.icon, contentDescription = null, modifier = Modifier.size(22.dp)) },
        selected = d == current,
        onClick = { onSelect(d) },
        modifier = Modifier.height(44.dp),
        colors = NavigationDrawerItemDefaults.colors(
            selectedContainerColor = OrangeSoft,
            selectedIconColor = Orange,
            selectedTextColor = OrangeDark,
            unselectedContainerColor = Color.Transparent,
        ),
    )
}

package com.alfred.app.ui.screens

import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.EventBusy
import androidx.compose.material.icons.outlined.FitnessCenter
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Restaurant
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.IconToggleButton
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.TabRowDefaults
import androidx.compose.material3.TabRowDefaults.tabIndicatorOffset
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.DocumentScanner
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.MonitorWeight
import androidx.compose.material.icons.outlined.RadioButtonUnchecked
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.material.icons.outlined.LocalFireDepartment
import androidx.compose.material.icons.outlined.Videocam
import androidx.compose.material.icons.outlined.RestaurantMenu
import androidx.compose.material.icons.outlined.HelpOutline
import androidx.compose.material3.AlertDialog
import androidx.compose.runtime.LaunchedEffect
import com.alfred.app.training.Exercises
import com.alfred.app.ui.training.WorkoutCoachDialog
import com.alfred.app.data.DayRecord
import com.alfred.app.data.MealLog
import com.alfred.app.data.ProgressStats
import com.alfred.app.ui.food.FoodResultSheet
import com.alfred.app.ui.food.FoodScannerDialog
import com.alfred.app.ui.food.ScanCapture
import com.alfred.app.ui.theme.Danger
import com.alfred.app.ui.theme.OrangeLight
import java.time.LocalDate
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.TextButton
import androidx.compose.material.icons.outlined.AccessibilityNew
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.NewReleases
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import com.alfred.app.ui.components.reminderCount
import com.alfred.app.ui.theme.Online
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.alfred.app.net.DayPlan
import com.alfred.app.net.Domain
import com.alfred.app.net.PlanItem
import com.alfred.app.net.WeekPlan
import com.alfred.app.ui.MainViewModel
import com.alfred.app.ui.components.EmptyState
import com.alfred.app.ui.theme.Divider
import com.alfred.app.ui.theme.Orange
import com.alfred.app.ui.theme.OrangeDark
import com.alfred.app.ui.theme.OrangeSoft
import com.alfred.app.ui.theme.TextSecondary
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale

private val DAY_SHORT = listOf("Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom")
private val DAY_LONG = listOf("Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica")

/** Converte "MON"/"monday"/"lun"/"lunedì"/"1" in indice 0..6 (lunedì = 0). */
internal fun dayIndex(raw: String): Int? {
    val s = raw.trim().lowercase(Locale.ROOT)
    s.toIntOrNull()?.let { return if (it in 1..7) it - 1 else null }
    return when {
        s.startsWith("mon") || s.startsWith("lun") -> 0
        s.startsWith("tue") || s.startsWith("mar") -> 1
        s.startsWith("wed") || s.startsWith("mer") -> 2
        s.startsWith("thu") || s.startsWith("gio") -> 3
        s.startsWith("fri") || s.startsWith("ven") -> 4
        s.startsWith("sat") || s.startsWith("sab") -> 5
        s.startsWith("sun") || s.startsWith("dom") -> 6
        else -> null
    }
}

private fun todayIndex(): Int = (Calendar.getInstance().get(Calendar.DAY_OF_WEEK) + 5) % 7

/** Giorni del mese della settimana corrente (lun..dom). */
private fun weekDates(): List<Int> {
    val c = Calendar.getInstance()
    c.add(Calendar.DAY_OF_MONTH, -todayIndex())
    return List(7) { c.get(Calendar.DAY_OF_MONTH).also { c.add(Calendar.DAY_OF_MONTH, 1) } }
}

@Composable
fun PlanScreen(vm: MainViewModel, domain: String, padding: PaddingValues) {
    val plans by vm.plans.collectAsStateWithLifecycle()
    val proposals by vm.proposals.collectAsStateWithLifecycle()
    val loadingSet by vm.loading.collectAsStateWithLifecycle()
    val active = plans[domain]
    val proposal = proposals[domain]
    val loading = domain in loadingSet
    val isNutrition = domain == Domain.NUTRITION

    // Con una proposta in attesa si mostra l'anteprima; si può tornare al programma attuale
    var showActive by rememberSaveable(proposal?.id) { mutableStateOf(false) }
    val isPreview = proposal != null && !(showActive && active != null)
    val plan = if (isPreview) proposal else active

    val today = remember { LocalDate.now() }
    // Settimana mostrata: quella corrente, oppure quella in cui il programma inizia se parte più avanti
    // (es. "da settimana prossima": si vede la settimana prossima, non quella di oggi)
    val start = plan?.startLocalDate()
    val thisMonday = remember { today.minusDays(today.dayOfWeek.value - 1L) }
    val weekStart = if (start != null && start.isAfter(thisMonday.plusDays(6))) start.minusDays(start.dayOfWeek.value - 1L)
                    else thisMonday
    val week = remember(weekStart) { List(7) { weekStart.plusDays(it.toLong()) } }
    val dates = remember(weekStart) { week.map { it.dayOfMonth } }
    val todayInWeek = week.indexOf(today)        // -1 se la settimana mostrata non è quella di oggi
    val firstPage = when {
        start != null && start.isAfter(today) && week.contains(start) -> week.indexOf(start)
        todayInWeek >= 0 -> todayInWeek
        else -> 0
    }
    val pager = rememberPagerState(initialPage = firstPage) { 7 }
    LaunchedEffect(weekStart, start) { pager.scrollToPage(firstPage) }
    val scope = rememberCoroutineScope()
    val byDay: Map<Int, DayPlan> = remember(plan) {
        plan?.days.orEmpty().mapNotNull { d -> dayIndex(d.day)?.let { it to d } }.toMap()
    }

    val progress by vm.progress.collectAsStateWithLifecycle()
    val body by vm.body.collectAsStateWithLifecycle()
    val need = body?.need   // fabbisogno: obiettivo quando il programma non c'è o non è iniziato
    val food by vm.food.collectAsStateWithLifecycle()
    var tab by rememberSaveable { mutableIntStateOf(0) } // 0 = Programma, 1 = Andamento
    var scanning by remember { mutableStateOf(false) }
    if (isNutrition) {
        val openScanner by vm.openFoodScanner.collectAsStateWithLifecycle()
        LaunchedEffect(openScanner) { if (openScanner) { scanning = true; vm.requestFoodScanner(false) } }
    }
    var capture by remember { mutableStateOf<ScanCapture?>(null) }
    var writing by remember { mutableStateOf(false) }
    var showBmi by remember { mutableStateOf(false) }
    var showBodyScan by remember { mutableStateOf(false) }                        // dialog "Scrivi pasto"
    var manual by remember { mutableStateOf<Pair<String, LocalDate>?>(null) } // descrizione + giorno in analisi
    var coachFor by remember { mutableStateOf<Pair<Int, PlanItem>?>(null) } // indice -1 = sessione libera
    var pickExercise by remember { mutableStateOf(false) }
    val recipeState by vm.recipe.collectAsStateWithLifecycle()
    var workoutResult by remember { mutableStateOf<com.alfred.app.net.WorkoutResult?>(null) }
    LaunchedEffect(Unit) { vm.workoutResults.collect { workoutResult = it } }

    // pasti del piano di oggi (per collegare la foto e dare contesto all'agent)
    val todayMeals: List<Pair<Int, PlanItem>> = remember(active) {
        if (!isNutrition) emptyList()
        else active?.days?.firstOrNull { dayIndex(it.day) == todayIndex() }?.items.orEmpty()
            .mapIndexed { i, it -> i to it }
    }
    val mealHint = todayMeals.joinToString("; ") { (_, m) -> listOfNotNull(m.time, m.title, m.detail).joinToString(" ") }
        .ifBlank { null }

    Box(Modifier.fillMaxSize().background(Color.White).padding(padding)) {
        Column(Modifier.fillMaxSize()) {
            if (proposal != null) {
                ProposalBanner(
                    proposal = proposal,
                    isNutrition = isNutrition,
                    previewing = isPreview,
                    hasActive = active != null,
                    onToggle = { showActive = !showActive },
                    onConfirm = { vm.confirmPlan(domain) },
                    onReject = { vm.rejectPlan(domain) },
                )
            } else {
                PlanHeader(plan, isNutrition, loading, vm.reminderCount(domain),
                    onRegenerate = { vm.requestPlan(domain, regenerate = true) },
                    onDelete = { vm.deletePlan(domain) },
                    onBmi = if (isNutrition) ({ showBmi = true }) else null,
                    onBodyScan = { showBodyScan = true })
            }

            if (active != null && !isPreview) {
                TabRow(
                    selectedTabIndex = tab,
                    containerColor = Color.White,
                    contentColor = Orange,
                    indicator = { pos ->
                        TabRowDefaults.SecondaryIndicator(Modifier.tabIndicatorOffset(pos[tab]), color = Orange)
                    },
                ) {
                    listOf("Programma", "Andamento").forEachIndexed { i, label ->
                        Tab(
                            selected = tab == i, onClick = { tab = i },
                            text = { Text(label, fontWeight = if (tab == i) FontWeight.SemiBold else FontWeight.Normal) },
                            selectedContentColor = Orange, unselectedContentColor = TextSecondary,
                        )
                    }
                }
            }

            if (tab == 1 && active != null && !isPreview) {
                ProgressTab(domain, progress, onDeleteMeal = vm::deleteMeal, needKcal = need?.targetKcal ?: 0)
                return@Column
            }

            // programma confermato ma non ancora iniziato: lo dico chiaramente
            plan?.startLocalDate()?.takeIf { it.isAfter(today) }?.let { start ->
                Text(
                    "Il programma inizia " + (if (start == today.plusDays(1)) "domani, " else "") +
                        start.format(java.time.format.DateTimeFormatter.ofPattern("EEEE d MMMM", java.util.Locale.ITALIAN)) +
                        (if (isPreview) "" else ": fino ad allora niente promemoria né spunte."),
                    style = MaterialTheme.typography.bodyMedium, color = OrangeDark, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.fillMaxWidth().background(OrangeSoft).padding(horizontal = 16.dp, vertical = 8.dp),
                )
            }
            if (weekStart != thisMonday) Text(
                "Settimana dal " + weekStart.format(java.time.format.DateTimeFormatter.ofPattern("d MMMM", java.util.Locale.ITALIAN)),
                style = MaterialTheme.typography.labelLarge, color = TextSecondary,
                modifier = Modifier.padding(start = 16.dp, top = 8.dp),
            )
            DaySelector(selected = pager.currentPage, dates = dates, hasPlan = byDay.keys, today = todayInWeek) { i ->
                scope.launch { pager.animateScrollToPage(i) }
            }
            if (loading) LinearProgressIndicator(Modifier.fillMaxWidth(), color = Orange, trackColor = OrangeSoft)
            else HorizontalDivider(color = Divider)

            if (plan == null) {
                if (loading) {
                    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                        CircularProgressIndicator(color = Orange)
                    }
                } else {
                    EmptyState(
                        icon = if (isNutrition) Icons.Outlined.Restaurant else Icons.Outlined.FitnessCenter,
                        title = "Nessun piano disponibile",
                        message = if (isNutrition) "Il nutrizionista non ha ancora elaborato il tuo piano alimentare. " +
                                      "Puoi chiederlo qui o in chat, con obiettivo, peso ed eventuali intolleranze."
                                  else "Il personal trainer non ha ancora elaborato la tua scheda. " +
                                      "Puoi chiederla qui o in chat: ti chiederà giorni e orari in cui ti alleni.",
                        actionLabel = if (isNutrition) "Chiedi al nutrizionista" else "Chiedi al personal trainer",
                        onAction = { vm.requestPlan(domain, regenerate = true) },
                    )
                }
                return@Column
            }

            HorizontalPager(state = pager, modifier = Modifier.fillMaxSize()) { page ->
                val day = byDay[page]
                val date = week[page]
                val record = if (isPreview) null else progress.day(domain, date)
                val meals = if (isNutrition && !isPreview) progress.meals.filter { it.date == date.toString() } else emptyList()
                if (start != null && date.isBefore(start) && meals.isEmpty()) {
                    // giorni prima dell'inizio: il programma non vale ancora
                    EmptyState(
                        icon = Icons.Outlined.EventBusy,
                        title = DAY_LONG[page],
                        message = "Il programma inizia " +
                            start.format(java.time.format.DateTimeFormatter.ofPattern("EEEE d MMMM", java.util.Locale.ITALIAN)) + ".",
                    )
                } else if ((day == null || day.items.isEmpty()) && meals.isEmpty()) {
                    EmptyState(
                        icon = Icons.Outlined.EventBusy,
                        title = DAY_LONG[page],
                        message = if (isNutrition) "Nessun pasto pianificato per questo giorno."
                                  else "Giorno di riposo 💤",
                    )
                } else {
                    DayContent(
                        day = day ?: DayPlan(day = "", items = emptyList()),
                        index = page,
                        isNutrition = isNutrition,
                        record = record,
                        checkable = !isPreview && !date.isAfter(today) && (plan?.startedBy(date) ?: true),
                        kcal = if (isNutrition && !isPreview) ProgressStats.kcalFor(progress, date, need?.targetKcal ?: 0) else null,
                        kcalFromPlan = (progress.day(Domain.NUTRITION, date)?.kcal?.sum() ?: 0) > 0,
                        macroTargets = need?.let { Triple(it.proteinG, it.carbsG, it.fatG) },
                        meals = meals,
                        onToggle = { i -> vm.toggleDone(domain, date, i) },
                        onDeleteMeal = vm::deleteMeal,
                        // "come si fa?": ricetta del pasto (grammature del piano) o spiegazione dell'esercizio
                        onRecipe = if (isNutrition) { i -> day?.items?.getOrNull(i)?.let(vm::requestRecipe) }
                                   else { i -> day?.items?.getOrNull(i)?.let(vm::requestExercise) },
                        // coach con fotocamera: solo allenamento, programma attivo, oggi
                        onCoach = if (!isNutrition && !isPreview && date == today && (plan?.startedBy(date) ?: true)) { i ->
                            day?.items?.getOrNull(i)?.let { coachFor = i to it }
                        } else null,
                    )
                }
            }
        }

        // Scanner del cibo: sempre disponibile nella scheda "Programma" (anche senza programma: conta le calorie)
        if (isNutrition && tab == 0) {
            Column(
                Modifier.align(Alignment.BottomEnd).padding(20.dp),
                horizontalAlignment = Alignment.End,
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                // senza foto: "una tazza di latte e cereali"
                ExtendedFloatingActionButton(
                    onClick = { writing = true },
                    containerColor = Color.White, contentColor = Orange,
                    icon = { Icon(Icons.Outlined.Edit, null) },
                    text = { Text("Scrivi pasto") },
                )
                ExtendedFloatingActionButton(
                    onClick = { scanning = true },
                    containerColor = Orange, contentColor = Color.White,
                    icon = { Icon(Icons.Outlined.DocumentScanner, null) },
                    text = { Text("Scansiona pasto") },
                )
            }
        }
        // Coach con fotocamera: sempre disponibile, per allenarsi anche fuori programma
        if (!isNutrition && tab == 0) {
            ExtendedFloatingActionButton(
                onClick = { pickExercise = true },
                containerColor = Orange, contentColor = Color.White,
                icon = { Icon(Icons.Outlined.Videocam, null) },
                text = { Text("Coach") },
                modifier = Modifier.align(Alignment.BottomEnd).padding(20.dp),
            )
        }
    }

    recipeState?.let { st ->
        com.alfred.app.ui.food.RecipeSheet(
            st, onDismiss = vm::dismissRecipe,
            actions = (st as? com.alfred.app.data.RecipeState.Ready)?.let { ready ->
                com.alfred.app.ui.food.RecipeActions(onToggleSave = { vm.saveNewRecipe(ready.recipe) })
            },
        )
    }
    val exerciseState by vm.exercise.collectAsStateWithLifecycle()
    exerciseState?.let { com.alfred.app.ui.training.ExerciseSheet(it, onDismiss = vm::dismissExercise) }

    if (pickExercise) {
        AlertDialog(
            onDismissRequest = { pickExercise = false },
            containerColor = Color.White,
            icon = { Icon(Icons.Outlined.Videocam, null, tint = Orange) },
            title = { Text("Con quale esercizio?") },
            text = {
                Column {
                    Exercises.all.values.forEach { spec ->
                        Column(
                            Modifier.fillMaxWidth().clickable {
                                pickExercise = false
                                coachFor = -1 to PlanItem(
                                    title = spec.label, exercise = spec.kind.name.lowercase(),
                                    sets = 3, reps = if (spec.isHold) null else 10,
                                    holdSec = if (spec.isHold) 30 else null, restSec = if (spec.isHold) 45 else 60,
                                )
                            }.padding(vertical = 8.dp),
                        ) {
                            Text(spec.label, fontWeight = FontWeight.SemiBold)
                            Text(spec.viewHint, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                        }
                    }
                    Text(
                        "3 serie da 10 (plank 3×30 s). Le serie del programma partono dal tasto sotto ogni esercizio.",
                        style = MaterialTheme.typography.labelSmall, color = TextSecondary,
                        modifier = Modifier.padding(top = 8.dp),
                    )
                }
            },
            confirmButton = { TextButton(onClick = { pickExercise = false }) { Text("Annulla", color = TextSecondary) } },
        )
    }

    if (scanning) {
        FoodScannerDialog(
            onDismiss = { scanning = false },
            onCaptured = { cap ->
                scanning = false
                capture = cap
                vm.analyzeFood(cap.jpeg, mealHint, null, cap.labels)
            },
        )
    }
    coachFor?.let { (index, item) ->
        val spec = remember(item) { Exercises.detect(item) }
        if (spec == null) {
            LaunchedEffect(item) { coachFor = null }
        } else {
            val target = remember(item) { Exercises.target(item, spec) }
            WorkoutCoachDialog(
                spec = spec, target = target, title = item.title,
                onDismiss = { coachFor = null },
                onFinish = { outcome ->
                    val completed = outcome.sets.size >= target.sets && outcome.sets.all { s ->
                        if (spec.isHold) (s.holdSec ?: 0) >= (target.holdSec ?: 0) * 0.8
                        else s.reps >= (target.reps ?: 0) * 0.8
                    }
                    val fromPlan = index >= 0
                    vm.logWorkout(item, index.takeIf { fromPlan }, active?.id?.takeIf { fromPlan },
                        spec.kind.name.lowercase(), outcome, target, completed)
                    coachFor = null
                },
            )
        }
    }
    workoutResult?.let { r ->
        AlertDialog(
            onDismissRequest = { workoutResult = null },
            containerColor = Color.White,
            icon = { Icon(Icons.Outlined.LocalFireDepartment, null, tint = Orange) },
            title = { Text("${r.kcal} kcal bruciate") },
            text = {
                Column {
                    r.activity?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = TextSecondary) }
                    r.feedback?.let { Spacer(Modifier.height(8.dp)); Text(it) }
                }
            },
            confirmButton = { TextButton(onClick = { workoutResult = null }) { Text("OK", color = Orange) } },
        )
    }
    if (showBmi) com.alfred.app.ui.food.BmiSheet(vm, onDismiss = { showBmi = false },
        onBodyScan = { showBmi = false; showBodyScan = true })
    if (showBodyScan) com.alfred.app.ui.body.BodyScanScreen(vm, onDismiss = { showBodyScan = false })
    if (writing) ManualMealDialog(
        todayMeals = todayMeals,
        onDismiss = { writing = false },
        onEstimate = { text, date ->
            writing = false
            manual = text to date
            vm.analyzeFoodText(text, mealHint.takeIf { date == LocalDate.now() })
        },
    )
    manual?.let { (text, date) ->
        val isToday = date == LocalDate.now()
        FoodResultSheet(
            capture = null,
            description = text,
            analysis = food,
            todayMeals = if (isToday) todayMeals else emptyList(),
            onRetry = { vm.analyzeFoodText(text, mealHint.takeIf { isToday }) },
            // scritto a mano: la correzione sostituisce la descrizione
            onCorrect = { fix -> manual = fix to date; vm.analyzeFoodText(fix, mealHint.takeIf { isToday }) },
            onLookup = { q -> vm.lookupFoodItem(q) },
            onCorrection = { wrong, right -> vm.sendFoodCorrection(wrong, right) },
            onSave = { title, items, kcal, plannedIndex ->
                vm.logMealOn(title, items, kcal, plannedIndex, date)
                manual = null
                vm.resetFood()
            },
            onDismiss = { manual = null; vm.resetFood() },
        )
    }
    capture?.let { cap ->
        FoodResultSheet(
            capture = cap,
            analysis = food,
            todayMeals = todayMeals,
            onRetry = { vm.analyzeFood(cap.jpeg, mealHint, null, cap.labels) },
            onCorrect = { fix -> vm.analyzeFood(cap.jpeg, mealHint, null, cap.labels, correction = fix) },
            onLookup = { q -> vm.lookupFoodItem(q) },
            onCorrection = { wrong, right -> vm.sendFoodCorrection(wrong, right) },
            onSave = { title, items, kcal, plannedIndex ->
                vm.logMeal(title, items, kcal, plannedIndex, cap.jpeg)
                capture = null
                vm.resetFood()
            },
            onDismiss = { capture = null; vm.resetFood() },
        )
    }
}

@Composable
private fun PlanHeader(
    plan: WeekPlan?, isNutrition: Boolean, loading: Boolean, reminders: Int, onRegenerate: () -> Unit,
    onDelete: () -> Unit,
    onBmi: (() -> Unit)? = null,
    onBodyScan: (() -> Unit)? = null,
) {
    var menu by remember { mutableStateOf(false) }
    var confirmDelete by remember { mutableStateOf(false) }
    if (confirmDelete) androidx.compose.material3.AlertDialog(
        onDismissRequest = { confirmDelete = false },
        title = { Text(if (isNutrition) "Eliminare il piano alimentare?" else "Eliminare la scheda di allenamento?") },
        text = { Text("Spariscono il programma e i suoi promemoria, anche dal server. Lo storico dei progressi resta.") },
        confirmButton = { TextButton(onClick = { confirmDelete = false; onDelete() }) { Text("Elimina", color = Danger) } },
        dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Annulla") } },
    )
    Surface(color = OrangeSoft, modifier = Modifier.fillMaxWidth()) {
        Row(Modifier.padding(start = 16.dp, end = 4.dp, top = 12.dp, bottom = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(40.dp).clip(CircleShape).background(Orange), contentAlignment = Alignment.Center) {
                Icon(
                    if (isNutrition) Icons.Outlined.Restaurant else Icons.Outlined.FitnessCenter,
                    contentDescription = null, tint = Color.White,
                )
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(
                    plan?.title ?: if (isNutrition) "Piano alimentare settimanale" else "Scheda di allenamento settimanale",
                    style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold,
                )
                if (plan != null) Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Outlined.CheckCircle, null, tint = Online, modifier = Modifier.size(14.dp))
                    Spacer(Modifier.width(4.dp))
                    Text(
                        if (reminders > 0) "Attivo · $reminders promemoria" else "Attivo · promemoria disattivati",
                        style = MaterialTheme.typography.labelMedium, color = Online,
                    )
                }
                val sub = plan?.notes ?: plan?.generatedAt?.let {
                    "Elaborato dagli agent il " + SimpleDateFormat("d MMM 'alle' HH:mm", Locale.ITALY).format(Date(it))
                } ?: "Elaborato dagli agent AI"
                Text(sub, style = MaterialTheme.typography.bodySmall, color = TextSecondary, maxLines = 2)
            }
            if (onBodyScan != null) IconButton(onClick = onBodyScan) {
                Icon(Icons.Outlined.AccessibilityNew, contentDescription = "Il mio corpo in 3D", tint = OrangeDark)
            }
            if (onBmi != null) IconButton(onClick = onBmi) {
                Icon(Icons.Outlined.MonitorWeight, contentDescription = "Peso e BMI", tint = OrangeDark)
            }
            IconButton(onClick = onRegenerate, enabled = !loading) {
                Icon(Icons.Outlined.Refresh, contentDescription = "Rigenera piano", tint = OrangeDark)
            }
            if (plan != null) Box {
                IconButton(onClick = { menu = true }) {
                    Icon(Icons.Outlined.MoreVert, contentDescription = "Altro", tint = OrangeDark)
                }
                androidx.compose.material3.DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                    androidx.compose.material3.DropdownMenuItem(
                        text = { Text("Elimina programma", color = Danger) },
                        leadingIcon = { Icon(Icons.Outlined.DeleteOutline, null, tint = Danger) },
                        onClick = { menu = false; confirmDelete = true },
                    )
                }
            }
        }
    }
}

@Composable
private fun ProposalBanner(
    proposal: WeekPlan,
    isNutrition: Boolean,
    previewing: Boolean,
    hasActive: Boolean,
    onToggle: () -> Unit,
    onConfirm: () -> Unit,
    onReject: () -> Unit,
) {
    Surface(color = Orange, modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.NewReleases, null, tint = Color.White)
                Spacer(Modifier.width(8.dp))
                Column(Modifier.weight(1f)) {
                    Text(
                        (if (isNutrition) "Nuovo programma alimentare" else "Nuova scheda di allenamento") +
                            if (previewing) " · da confermare" else "",
                        color = Color.White, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold,
                    )
                    Text(
                        if (previewing) "Anteprima: NON è ancora attivo. Con \"Avvia programma\" partono " +
                            "promemoria (${proposal.reminderCount()} a settimana) e spunte."
                        else "Stai guardando il programma attuale",
                        color = Color.White.copy(alpha = 0.9f), style = MaterialTheme.typography.bodySmall,
                    )
                }
                if (hasActive) TextButton(onClick = onToggle) {
                    Text(if (previewing) "Attuale" else "Nuovo", color = Color.White)
                }
            }
            proposal.notes?.let {
                Spacer(Modifier.height(6.dp))
                Text(it, color = Color.White, style = MaterialTheme.typography.bodySmall, maxLines = 3)
            }
            Spacer(Modifier.height(10.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(
                    onClick = onConfirm,
                    colors = ButtonDefaults.buttonColors(containerColor = Color.White, contentColor = OrangeDark),
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.weight(1f),
                ) { Text("Avvia programma", fontWeight = FontWeight.SemiBold) }
                OutlinedButton(
                    onClick = onReject,
                    border = BorderStroke(1.dp, Color.White),
                    shape = RoundedCornerShape(12.dp),
                ) { Text("Rifiuta", color = Color.White) }
            }
        }
    }
}

@Composable
private fun DaySelector(selected: Int, dates: List<Int>, hasPlan: Set<Int>, today: Int, onSelect: (Int) -> Unit) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 10.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        repeat(7) { i ->
            val isSel = i == selected
            Column(
                Modifier
                    .weight(1f)
                    .clip(RoundedCornerShape(14.dp))
                    .clickable { onSelect(i) }
                    .padding(vertical = 4.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text(
                    DAY_SHORT[i],
                    style = MaterialTheme.typography.labelMedium,
                    color = if (isSel) Orange else TextSecondary,
                    fontWeight = if (isSel) FontWeight.SemiBold else FontWeight.Normal,
                )
                Spacer(Modifier.height(4.dp))
                Box(
                    Modifier
                        .size(36.dp)
                        .clip(CircleShape)
                        .background(if (isSel) Orange else Color.Transparent)
                        .then(
                            if (!isSel && i == today) Modifier.border(1.5.dp, Orange, CircleShape) else Modifier
                        ),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        dates[i].toString(),
                        color = if (isSel) Color.White else MaterialTheme.colorScheme.onSurface,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
                Spacer(Modifier.height(4.dp))
                Box(
                    Modifier.size(5.dp).clip(CircleShape)
                        .background(if (i in hasPlan) Orange.copy(alpha = if (isSel) 1f else 0.5f) else Color.Transparent)
                )
            }
        }
    }
}

@Composable
private fun DayContent(
    day: DayPlan,
    index: Int,
    isNutrition: Boolean,
    record: DayRecord?,
    checkable: Boolean,
    kcal: ProgressStats.KcalDay?,
    meals: List<MealLog>,
    kcalFromPlan: Boolean = true,
    macroTargets: Triple<Int, Int, Int>? = null,
    onToggle: (Int) -> Unit,
    onDeleteMeal: (String) -> Unit,
    onCoach: ((Int) -> Unit)? = null,
    onRecipe: ((Int) -> Unit)? = null,
) {
    val done = record?.done.orEmpty().toSet()
    LazyColumn(
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 96.dp),
        modifier = Modifier.fillMaxSize(),
    ) {
        item {
            Text(DAY_LONG[index], style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
            day.title?.let {
                Text(it, style = MaterialTheme.typography.titleMedium, color = OrangeDark, fontWeight = FontWeight.SemiBold)
            }
            // avanzamento del giorno
            if (checkable && day.items.isNotEmpty()) {
                val count = day.items.indices.count { it in done }
                Spacer(Modifier.height(10.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        "$count/${day.items.size} " + if (isNutrition) "pasti" else "esercizi",
                        style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold,
                    )

                }
                Spacer(Modifier.height(6.dp))
                LinearProgressIndicator(
                    progress = { count.toFloat() / day.items.size },
                    modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(3.dp)),
                    color = Orange, trackColor = OrangeSoft,
                )
            }
            // calorie del giorno: consumate / obiettivo, quanto resta, macronutrienti dei pasti registrati
            if (isNutrition && kcal != null && (kcal.target > 0 || meals.isNotEmpty())) {
                Spacer(Modifier.height(12.dp))
                com.alfred.app.ui.food.KcalDayCard(
                    consumed = kcal.consumed, target = kcal.target, fromPlan = kcalFromPlan, meals = meals,
                    // i grammi del fabbisogno valgono come riferimento solo senza programma
                    macroTargets = macroTargets.takeIf { !kcalFromPlan },
                )
            }
            day.summary?.let {
                Spacer(Modifier.height(10.dp))
                Row(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(OrangeSoft).padding(12.dp),
                    verticalAlignment = Alignment.Top,
                ) {
                    Icon(Icons.Outlined.AutoAwesome, null, tint = Orange, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(8.dp))
                    Text(it, style = MaterialTheme.typography.bodyMedium)
                }
            }
            Spacer(Modifier.height(16.dp))
        }
        items(day.items.size) { i ->
            TimelineItem(
                day.items[i], isFirst = i == 0, isLast = i == day.items.lastIndex,
                checked = i in done, checkable = checkable, isNutrition = isNutrition,
                onToggle = { onToggle(i) },
                onCoach = onCoach?.takeIf { Exercises.detect(day.items[i]) != null }?.let { f -> { f(i) } },
                onRecipe = onRecipe?.let { f -> { f(i) } },
            )
        }
        if (meals.isNotEmpty()) {
            item {
                Spacer(Modifier.height(8.dp))
                Text("Pasti registrati", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(6.dp))
            }
            items(meals.size) { i -> MealLogRow(meals[i], onDelete = { onDeleteMeal(meals[i].id) }) }
        }
    }
}

@Composable
private fun TimelineItem(
    item: PlanItem,
    isFirst: Boolean,
    isLast: Boolean,
    checked: Boolean,
    checkable: Boolean,
    isNutrition: Boolean,
    onToggle: () -> Unit,
    onCoach: (() -> Unit)? = null,
    onRecipe: (() -> Unit)? = null,
) {
    Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min)) {
        // colonna orario
        Box(Modifier.width(52.dp).padding(top = 14.dp)) {
            Text(
                item.time ?: "",
                style = MaterialTheme.typography.labelLarge,
                color = if (checked) TextSecondary else OrangeDark,
                fontWeight = FontWeight.SemiBold,
            )
        }
        // linea timeline: il pallino diventa una spunta quando è fatto
        Box(Modifier.width(20.dp).fillMaxHeight(), contentAlignment = Alignment.TopCenter) {
            Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxHeight()) {
                Box(Modifier.width(2.dp).height(16.dp).background(if (isFirst) Color.Transparent else Divider))
                if (checked) Icon(Icons.Filled.CheckCircle, null, tint = Orange, modifier = Modifier.size(14.dp))
                else Box(Modifier.size(10.dp).clip(CircleShape).background(Orange))
                Box(Modifier.width(2.dp).weight(1f).background(if (isLast) Color.Transparent else Divider))
            }
        }
        Card(
            modifier = Modifier.weight(1f).padding(start = 8.dp, bottom = 12.dp),
            shape = RoundedCornerShape(14.dp),
            colors = CardDefaults.cardColors(containerColor = if (checked) OrangeSoft else Color.White),
            border = BorderStroke(1.dp, if (checked) OrangeLight else Divider),
            elevation = CardDefaults.cardElevation(defaultElevation = 0.dp),
        ) {
            Row(Modifier.padding(start = 14.dp, top = 12.dp, bottom = 12.dp, end = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(
                            item.title,
                            style = MaterialTheme.typography.titleSmall,
                            fontWeight = FontWeight.SemiBold,
                            textDecoration = if (checked) TextDecoration.LineThrough else null,
                            color = if (checked) TextSecondary else Color.Unspecified,
                            modifier = Modifier.weight(1f, fill = false),
                        )
                        item.tag?.let {
                            Spacer(Modifier.width(8.dp))
                            Surface(shape = RoundedCornerShape(50), color = if (checked) Color.White else OrangeSoft) {
                                Text(
                                    it,
                                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 3.dp),
                                    style = MaterialTheme.typography.labelMedium,
                                    color = OrangeDark,
                                    fontWeight = FontWeight.SemiBold,
                                )
                            }
                        }
                    }
                    item.detail?.let {
                        Spacer(Modifier.height(4.dp))
                        Text(it, style = MaterialTheme.typography.bodyMedium, color = TextSecondary)
                    }
                    if (onRecipe != null) {
                        TextButton(
                            onClick = onRecipe,
                            contentPadding = PaddingValues(horizontal = 0.dp, vertical = 0.dp),
                            modifier = Modifier.height(32.dp),
                        ) {
                            Icon(if (isNutrition) Icons.Outlined.RestaurantMenu else Icons.Outlined.HelpOutline, null,
                                tint = Orange, modifier = Modifier.size(16.dp))
                            Spacer(Modifier.width(4.dp))
                            Text(if (isNutrition) "Ricetta" else "Come si fa?", color = Orange,
                                style = MaterialTheme.typography.labelLarge)
                        }
                    }
                    if (onCoach != null && !checked) {
                        Spacer(Modifier.height(8.dp))
                        Button(
                            onClick = onCoach,
                            colors = ButtonDefaults.buttonColors(containerColor = Orange),
                            shape = RoundedCornerShape(10.dp),
                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                            modifier = Modifier.height(34.dp),
                        ) {
                            Icon(Icons.Outlined.Videocam, null, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("Allenati con il coach", style = MaterialTheme.typography.labelLarge)
                        }
                    }
                }
                if (checkable) {
                    IconToggleButton(checked = checked, onCheckedChange = { onToggle() }) {
                        Icon(
                            if (checked) Icons.Filled.CheckCircle else Icons.Outlined.RadioButtonUnchecked,
                            contentDescription = if (checked) "Segna come non fatto"
                                else if (isNutrition) "Segna come mangiato" else "Segna come fatto",
                            tint = if (checked) Orange else TextSecondary,
                            modifier = Modifier.size(30.dp),
                        )
                    }
                }
            }
        }
    }
}

@Composable
internal fun MealLogRow(meal: MealLog, onDelete: () -> Unit) {
    var details by remember { mutableStateOf(false) }   // tocco sul pasto → nutrienti e alimenti
    if (details) com.alfred.app.ui.food.MealDetailSheet(meal, onDelete = onDelete, onDismiss = { details = false })
    Row(
        Modifier.fillMaxWidth().padding(vertical = 4.dp).clip(RoundedCornerShape(14.dp))
            .border(1.dp, Divider, RoundedCornerShape(14.dp)).clickable { details = true }.padding(8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        val thumb = remember(meal.photoPath) {
            meal.photoPath?.let { runCatching { android.graphics.BitmapFactory.decodeFile(it)?.asImageBitmap() }.getOrNull() }
        }
        if (thumb != null) {
            androidx.compose.foundation.Image(
                thumb, null, contentScale = androidx.compose.ui.layout.ContentScale.Crop,
                modifier = Modifier.size(52.dp).clip(RoundedCornerShape(10.dp)),
            )
        } else {
            Box(Modifier.size(52.dp).clip(RoundedCornerShape(10.dp)).background(OrangeSoft), contentAlignment = Alignment.Center) {
                Icon(Icons.Outlined.Restaurant, null, tint = Orange)
            }
        }
        Spacer(Modifier.width(10.dp))
        Column(Modifier.weight(1f)) {
            Text(meal.title, style = MaterialTheme.typography.bodyLarge, maxLines = 1)
            Text(
                SimpleDateFormat("HH:mm", Locale.ITALY).format(Date(meal.ts)) +
                    (if (meal.plannedItemIndex == null) " · extra" else "") +
                    (meal.protein?.let { " · P ${it.toInt()}g" } ?: "") +
                    (meal.carbs?.let { " C ${it.toInt()}g" } ?: "") + (meal.fat?.let { " G ${it.toInt()}g" } ?: ""),
                style = MaterialTheme.typography.bodySmall, color = TextSecondary,
            )
        }
        Text("${meal.kcal} kcal", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold, color = OrangeDark)
        IconButton(onClick = onDelete) { Icon(Icons.Outlined.DeleteOutline, "Elimina", tint = TextSecondary) }
    }
}


/**
 * "Scrivi pasto": descrizione libera ("una tazza di latte e cereali", "pizza margherita intera"), giorno (oggi/ieri)
 * e scorciatoie dai pasti del programma di oggi. Poi il server stima porzioni e calorie come per la foto.
 */
@Composable
private fun ManualMealDialog(
    todayMeals: List<Pair<Int, PlanItem>>,
    onDismiss: () -> Unit,
    onEstimate: (String, LocalDate) -> Unit,
) {
    var text by remember { mutableStateOf("") }
    var yesterday by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = Color.White,
        icon = { Icon(Icons.Outlined.Edit, null, tint = Orange) },
        title = { Text("Cosa hai mangiato?") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                androidx.compose.material3.OutlinedTextField(
                    value = text, onValueChange = { text = it.take(300) },
                    placeholder = { Text("Es. una tazza di latte e cereali") },
                    minLines = 2, modifier = Modifier.fillMaxWidth(),
                    keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(
                        capitalization = androidx.compose.ui.text.input.KeyboardCapitalization.Sentences),
                )
                Text("Se le sai, scrivi le quantità: la stima viene più precisa.",
                    style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf(false to "Oggi", true to "Ieri").forEach { (y, label) ->
                        androidx.compose.material3.FilterChip(
                            selected = yesterday == y, onClick = { yesterday = y }, label = { Text(label) },
                            colors = androidx.compose.material3.FilterChipDefaults.filterChipColors(
                                selectedContainerColor = Orange, selectedLabelColor = Color.White),
                        )
                    }
                }
                if (todayMeals.isNotEmpty() && !yesterday) {
                    Text("Dal programma di oggi", style = MaterialTheme.typography.labelLarge)
                    androidx.compose.foundation.lazy.LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        items(todayMeals.size) { i ->
                            val m = todayMeals[i].second
                            androidx.compose.material3.AssistChip(
                                onClick = { text = listOfNotNull(m.title, m.detail).joinToString(": ") },
                                label = { Text(m.title, maxLines = 1) },
                            )
                        }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(
                enabled = text.isNotBlank(),
                onClick = { onEstimate(text.trim(), if (yesterday) LocalDate.now().minusDays(1) else LocalDate.now()) },
            ) { Text("Stima calorie", color = Orange) }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Annulla") } },
    )
}

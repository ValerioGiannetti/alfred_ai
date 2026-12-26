package com.alfred.app.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.alfred.app.AppContainer
import com.alfred.app.data.AppSettings
import com.alfred.app.voice.ListenerStateBus
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch

class MainViewModel(private val c: AppContainer) : ViewModel() {

    private val repo = c.repository

    val settings: StateFlow<AppSettings?> =
        c.settings.settings.stateIn(viewModelScope, SharingStarted.Eagerly, null)

    val connection = repo.connection
    val messages = repo.messages
    val typing = repo.typing
    val plans = repo.plans
    val proposals = repo.proposals
    val cards = repo.cards
    val loading = repo.loading
    val errors = repo.errors
    val progress = c.progress.data
    val food = repo.food
    val trips = repo.trips
    fun requestTrips() = repo.requestTrips()
    fun tripToggle(trip: com.alfred.app.net.Trip, c: com.alfred.app.net.TripCheck) =
        repo.updateTrip(com.alfred.app.net.TripUpdate(if (c.checked) "uncheck" else "check", trip.id, id = c.id))
    fun tripAddCheck(trip: com.alfred.app.net.Trip, text: String, category: String = "Bagaglio") =
        repo.updateTrip(com.alfred.app.net.TripUpdate("add_check", trip.id, text = text.trim(), category = category))
    fun tripRemoveCheck(trip: com.alfred.app.net.Trip, c: com.alfred.app.net.TripCheck) =
        repo.updateTrip(com.alfred.app.net.TripUpdate("remove_check", trip.id, id = c.id))
    fun tripRemoveItem(trip: com.alfred.app.net.Trip, item: com.alfred.app.net.TripItem) =
        repo.updateTrip(com.alfred.app.net.TripUpdate("remove_item", trip.id, id = item.id))
    fun tripCancel(trip: com.alfred.app.net.Trip) = repo.updateTrip(com.alfred.app.net.TripUpdate("cancel_trip", trip.id))
    val openFoodScanner = repo.openFoodScanner
    fun requestFoodScanner(open: Boolean = true) = repo.requestFoodScanner(open)
    fun setMealCheck(enabled: Boolean) = viewModelScope.launch { c.settings.setMealCheck(enabled) }
    fun setKcalAlert(enabled: Boolean) = viewModelScope.launch { c.settings.setKcalAlert(enabled) }
    val kcalAlerts = c.progress.kcalAlerts
    fun setProactive(enabled: Boolean) = viewModelScope.launch { c.settings.setProactive(enabled) }
    /** Accesa dopo i permessi di Health Connect; spenta → il server cancella i riepiloghi. */
    fun setDndMeetings(enabled: Boolean) = viewModelScope.launch {
        c.settings.setDndMeetings(enabled)
        repo.sendDeviceSettings(enabled)
        if (!enabled) com.alfred.app.device.DndControl.applyPlan(c.context, emptyList())   // via il piano subito
    }

    fun setShareContacts(enabled: Boolean) = viewModelScope.launch {
        c.settings.setShareContacts(enabled)
        if (enabled) repo.syncContacts(force = true) else repo.clearContacts()
    }

    fun setShareHealth(enabled: Boolean) = viewModelScope.launch {
        c.settings.setShareHealth(enabled)
        if (enabled) repo.syncHealth(force = true) else repo.clearHealth()
    }

    // seconda entrata (BusinessScreen)
    val income = repo.income
    fun requestIncome() = repo.requestIncome()

    // clienti potenziali (LeadsScreen)
    val leads = repo.leads
    fun requestLeads() = repo.requestLeads()
    fun leadOp(id: Long, op: String, status: String? = null) = repo.leadOp(id, op, status)

    // fili aperti: card «Riprendi» in chat
    val threads = repo.threads
    fun closeThread(id: Long, op: String) = repo.closeThread(id, op)

    // piani di business (BusinessScreen)
    val businessPlans = repo.businessPlans
    val openBusiness = repo.openBusiness
    fun requestBusinessPlans() = repo.requestBusinessPlans()
    fun showBusiness(id: Long) = repo.openBusiness(id)
    fun closeBusiness() = repo.closeBusiness()
    fun businessOp(id: Long, op: String) = repo.businessOp(id, op)

    // ricerche approfondite
    val researches = repo.researches
    val openResearch = repo.openResearch
    fun requestResearches() = repo.requestResearches()

    // obiettivi lunghi (GoalsScreen)
    val goals = repo.goals
    fun requestGoals() = repo.requestGoals()
    fun goalAction(id: Long, action: String) = repo.goalAction(id, action)
    fun showResearch(id: Long) = repo.openResearch(id)
    fun closeResearch() = repo.closeResearch()
    fun researchOp(id: Long, op: String) = repo.researchOp(id, op)

    // officina
    val projects = repo.projects
    fun requestProjects() = repo.requestProjects()
    fun projectStep(p: com.alfred.app.net.Project, s: com.alfred.app.net.ProjectStep) =
        repo.updateProject(com.alfred.app.net.ProjectUpdate("step", p.id, idx = s.idx, done = !s.done))
    fun projectPart(p: com.alfred.app.net.Project, part: com.alfred.app.net.ProjectPart, status: String) =
        repo.updateProject(com.alfred.app.net.ProjectUpdate("part", p.id, partId = part.id, status = status))
    fun projectStatus(p: com.alfred.app.net.Project, status: String) =
        repo.updateProject(com.alfred.app.net.ProjectUpdate("status", p.id, status = status))
    fun projectDelete(p: com.alfred.app.net.Project) = repo.updateProject(com.alfred.app.net.ProjectUpdate("delete", p.id))
    fun projectDeleteNote(p: com.alfred.app.net.Project, n: com.alfred.app.net.ProjectNote) =
        repo.updateProject(com.alfred.app.net.ProjectUpdate("note_delete", p.id, itemId = n.id))
    fun projectDeleteDrawing(p: com.alfred.app.net.Project, d: com.alfred.app.net.ProjectDrawing) =
        repo.updateProject(com.alfred.app.net.ProjectUpdate("drawing_delete", p.id, itemId = d.id))
    fun projectDeleteModel(p: com.alfred.app.net.Project, m: com.alfred.app.net.ProjectModel) =
        repo.updateProject(com.alfred.app.net.ProjectUpdate("cad_delete", p.id, itemId = m.id))
    fun projectDeletePcb(p: com.alfred.app.net.Project, b: com.alfred.app.net.ProjectPcb) =
        repo.updateProject(com.alfred.app.net.ProjectUpdate("pcb_delete", p.id, itemId = b.id))
    fun deletePlan(domain: String) = repo.deletePlan(domain)
    val reports = repo.reports
    fun requestReports() = repo.requestReports()
    fun generateReport(month: String? = null) = repo.generateReport(month)
    val hasOlderMessages = repo.hasOlder
    fun loadOlderMessages() = repo.loadOlder()
    fun clearChat() = repo.clearChat()
    val recipes = repo.recipes
    fun requestRecipes() = repo.requestRecipes()
    fun recipeOp(op: String, id: Long) = repo.updateRecipes(com.alfred.app.net.RecipesUpdate(op, id = id))
    /** ⭐ sulla ricetta di un pasto del programma (non ha ancora un id nel ricettario). */
    fun saveNewRecipe(r: com.alfred.app.net.RecipeData) =
        repo.updateRecipes(com.alfred.app.net.RecipesUpdate("add", recipe = r.copy(requestId = null)))
    val body = repo.body
    fun requestBody() = repo.requestBody()
    fun updateBody(u: com.alfred.app.net.BodyUpdate) = repo.updateBody(u)
    val usage = repo.usage
    fun requestUsage(days: Int, onlyMe: Boolean = false) = repo.requestUsage(days, onlyMe)
    val autonomy = repo.autonomy
    val autoDone = repo.autoDone
    val autonomyNote = repo.autonomyNote
    fun requestAutonomy() = repo.requestAutonomy()
    fun autonomyUndo(logId: Long) = repo.autonomyUndo(logId)
    fun dismissAutoDone(logId: Long) = repo.dismissAutoDone(logId)
    fun autonomyRule(id: Long, enabled: Boolean? = null, delete: Boolean = false) = repo.autonomyRule(id, enabled, delete)
    fun triggerUpdate(id: Long, enabled: Boolean? = null, delete: Boolean = false) = repo.triggerUpdate(id, enabled, delete)
    fun lessonUpdate(id: Long, action: String) = repo.lessonUpdate(id, action)
    fun routineUpdate(on: Boolean) = repo.routineUpdate(on)
    fun clearAutonomyNote() = repo.clearAutonomyNote()
    val cadBuild = repo.cadBuild
    fun dismissCadBuild() = repo.dismissCadBuild()
    val bodyScan = repo.bodyScan
    val bodyScans = repo.bodyScans
    fun runBodyScan(r: com.alfred.app.net.BodyScanRun) = repo.runBodyScan(r)
    fun resetBodyScan() = repo.resetBodyScan()
    fun requestBodyScans() = repo.requestBodyScans()
    fun deleteBodyScan(id: Long?) = repo.deleteBodyScan(id)
    val documents = repo.documents
    fun requestDocuments() = repo.requestDocuments()
    fun saveDocument(d: com.alfred.app.net.PersonalDocument) =
        repo.updateDocuments(com.alfred.app.net.DocumentsUpdate("save", doc = d))
    fun deleteDocument(id: Long) = repo.updateDocuments(com.alfred.app.net.DocumentsUpdate("delete", id = id))
    val study = repo.study
    fun requestStudy() = repo.requestStudy()
    fun studyReview(card: com.alfred.app.net.StudyCard, correct: Boolean, finished: Boolean) =
        repo.updateStudy(com.alfred.app.net.StudyUpdate("review", cardId = card.id, correct = correct, finished = finished))
    fun studyTopic(path: com.alfred.app.net.StudyPath, idx: Int, status: String) =
        repo.updateStudy(com.alfred.app.net.StudyUpdate("topic", pathId = path.id, idx = idx, status = status))
    fun studyArchive(path: com.alfred.app.net.StudyPath) =
        repo.updateStudy(com.alfred.app.net.StudyUpdate("archive", pathId = path.id))
    fun studyDeletePath(path: com.alfred.app.net.StudyPath) =
        repo.updateStudy(com.alfred.app.net.StudyUpdate("delete", pathId = path.id))
    fun studyDeleteTopic(path: com.alfred.app.net.StudyPath, idx: Int) =
        repo.updateStudy(com.alfred.app.net.StudyUpdate("topic_delete", pathId = path.id, idx = idx))
    fun studyDeleteCard(cardId: Long) =
        repo.updateStudy(com.alfred.app.net.StudyUpdate("card_delete", cardId = cardId))
    fun studyDeleteExercise(id: Long) =
        repo.updateStudy(com.alfred.app.net.StudyUpdate("exercise_delete", exerciseId = id))
    // modalità ripasso
    val studySession = repo.studySession
    val studyReport = repo.studyReport
    val studyPdfs = repo.studyPdfs
    fun studyStart(pathId: Long?, mode: String, topics: List<Int>? = null) =
        repo.updateStudy(com.alfred.app.net.StudyUpdate("session_start", pathId = pathId, mode = mode,
            topics = topics?.takeIf { it.isNotEmpty() }))
    fun studyAnswer(sessionId: Long, item: com.alfred.app.net.StudyItem, correct: Boolean) =
        repo.updateStudy(com.alfred.app.net.StudyUpdate("answer", sessionId = sessionId, item = item.type,
            itemId = item.id, correct = correct))
    fun studyFinish(sessionId: Long) =
        repo.updateStudy(com.alfred.app.net.StudyUpdate("session_finish", sessionId = sessionId))
    fun closeStudySession() = repo.closeStudySession()
    fun dismissStudyPdf(p: com.alfred.app.net.StudyPdf) = repo.dismissStudyPdf(p)
    val pushStatus = com.alfred.app.push.PushManager.status
    fun retryPush() = repo.retryPush()
    val pantry = repo.pantry
    val product = repo.product
    fun requestPantry() = repo.requestPantry()
    fun lookupProduct(barcode: String, expiry: String? = null) = repo.lookupProduct(barcode, expiry)
    fun manualProduct() = repo.manualProduct()
    fun dismissProduct() = repo.dismissProduct()
    fun pantryAdd(name: String, qty: Double?, unit: String?, expires: String?, barcode: String?) =
        repo.updatePantry(com.alfred.app.net.PantryUpdate("add", name = name.trim(), qty = qty, unit = unit,
            expires = expires, barcode = barcode))
    fun pantrySetExpiry(item: com.alfred.app.net.PantryItem, expires: String) =
        repo.updatePantry(com.alfred.app.net.PantryUpdate("set_expiry", id = item.id, expires = expires))
    fun pantryConsume(item: com.alfred.app.net.PantryItem) =
        repo.updatePantry(com.alfred.app.net.PantryUpdate("consume", id = item.id))
    fun shoppingDone() = repo.updateShopping(com.alfred.app.net.ShoppingUpdate("done"))
    val shopping = repo.shopping
    fun requestShopping() = repo.requestShopping()
    fun shoppingAdd(name: String, qty: Double? = null, unit: String? = null) =
        repo.updateShopping(com.alfred.app.net.ShoppingUpdate("add", name = name.trim(), qty = qty, unit = unit))
    fun shoppingToggle(item: com.alfred.app.net.ShoppingItem) =
        repo.updateShopping(com.alfred.app.net.ShoppingUpdate(if (item.checked) "uncheck" else "check", id = item.id))
    fun shoppingRemove(item: com.alfred.app.net.ShoppingItem) =
        repo.updateShopping(com.alfred.app.net.ShoppingUpdate("remove", id = item.id))
    fun shoppingClearChecked() = repo.updateShopping(com.alfred.app.net.ShoppingUpdate("clear_checked"))
    fun shoppingFromPlan(days: Int = 7) = repo.updateShopping(com.alfred.app.net.ShoppingUpdate("from_plan", days = days))
    val listenState = ListenerStateBus.state
    val partialSpeech = ListenerStateBus.partial
    val lastVoiceCheck = ListenerStateBus.lastCheck
    val enrollProgress = ListenerStateBus.enroll

    fun sendChat(text: String, image: ByteArray? = null) = repo.sendChat(text, image = image)
    fun answerSuggestion(messageId: String, accepted: Boolean) = repo.answerSuggestion(messageId, accepted)
    fun rateMessage(messageId: String, rating: Int, comment: String? = null) = repo.rateMessage(messageId, rating, comment)
    fun requestPlan(domain: String, regenerate: Boolean) = repo.requestPlan(domain, regenerate)
    fun requestConcierge(type: String? = null, city: String? = null, query: String? = null) =
        repo.requestConcierge(type, city, query)
    val conciergeCity = repo.conciergeCity
    val booking = repo.booking
    fun setConciergeCity(city: String) = viewModelScope.launch {
        c.settings.setConciergeCity(city)
        c.settings.setConciergeUseLocation(false)   // città scelta a mano: vale finché non torni alla posizione
        repo.requestConcierge(city = city.trim())
    }
    val here = repo.here
    fun setShareLocation(on: Boolean) = viewModelScope.launch {
        c.settings.setShareLocation(on)
        if (on) repo.refreshLocation(force = true)
    }
    /** Dopo la richiesta del permesso all'avvio (concesso o no): non la ripeto. */
    fun locationAsked(granted: Boolean) = viewModelScope.launch {
        c.settings.setLocationAsked()
        if (granted) repo.refreshLocation(force = true)
    }
    /** "Usa la mia posizione": da chiamare dopo che il permesso è stato concesso. */
    fun useMyLocation() = viewModelScope.launch {
        c.settings.setConciergeUseLocation(true)
        repo.refreshLocation(force = true)
        repo.requestConcierge()
    }
    fun requestBooking(card: com.alfred.app.net.ConciergeCard, req: com.alfred.app.net.BookRequest) = repo.requestBooking(card, req)
    fun confirmBooking(p: com.alfred.app.net.BookingProposal) = repo.confirmBooking(p)
    fun cancelBooking(p: com.alfred.app.net.BookingProposal) = repo.cancelBooking(p)
    fun dismissBooking() = repo.dismissBooking()

    val action = repo.action
    val actionWaiting = repo.actionWaiting
    fun confirmAction(p: com.alfred.app.net.ActionProposal) = repo.confirmAction(p)
    fun cancelAction(p: com.alfred.app.net.ActionProposal) = repo.cancelAction(p)
    fun dismissAction() = repo.dismissAction()
    val googleAuthUrls = repo.googleAuthUrls

    val recipe = repo.recipe
    fun requestRecipe(item: com.alfred.app.net.PlanItem) = repo.requestRecipe(item)
    fun dismissRecipe() = repo.dismissRecipe()
    val exercise = repo.exercise
    fun requestExercise(item: com.alfred.app.net.PlanItem) = repo.requestExercise(item)
    fun dismissExercise() = repo.dismissExercise()
    fun confirmPlan(domain: String) = repo.confirmPlan(domain)
    fun rejectPlan(domain: String) = repo.rejectPlan(domain)
    fun toggleDone(domain: String, date: java.time.LocalDate, index: Int) = c.progress.toggle(domain, date, index)
    fun analyzeFood(jpeg: ByteArray, mealHint: String?, plannedKcal: Int?, detected: List<com.alfred.app.net.DetectedLabel>,
                    correction: String? = null) = repo.analyzeFood(jpeg, mealHint, plannedKcal, detected, correction)
    suspend fun lookupFoodItem(text: String) = repo.lookupFoodItem(text)
    fun sendFoodCorrection(wrong: String, right: String) = repo.sendFoodCorrection(wrong, right)
    fun resetFood() = repo.resetFood()
    fun analyzeFoodText(text: String, mealHint: String?) = repo.analyzeFoodText(text, mealHint)
    fun logMealOn(title: String, items: List<com.alfred.app.net.FoodItem>, kcal: Int, plannedIndex: Int?,
                  date: java.time.LocalDate) = c.progress.logMeal(title, items, kcal, plannedIndex, null, date)
    fun logMeal(title: String, items: List<com.alfred.app.net.FoodItem>, kcal: Int, plannedIndex: Int?, jpeg: ByteArray?) =
        c.progress.logMeal(title, items, kcal, plannedIndex, jpeg)
    fun deleteMeal(id: String) = c.progress.deleteMeal(id)
    val workoutResults = c.progress.workoutResults
    fun logWorkout(
        item: com.alfred.app.net.PlanItem, itemIndex: Int?, planId: String?, exercise: String,
        outcome: com.alfred.app.ui.training.WorkoutOutcome, target: com.alfred.app.training.Exercises.Target,
        completed: Boolean,
    ) = c.progress.logWorkout(
        title = item.title, detail = item.detail, exercise = exercise, itemIndex = itemIndex, planId = planId,
        sets = outcome.sets.mapIndexed { i, s ->
            com.alfred.app.net.WorkoutSetPayload(
                setIndex = i + 1, reps = s.reps, targetReps = target.reps, partialReps = s.partials,
                holdSec = s.holdSec, durationSec = s.durationSec, avgRepSec = s.avgRepSec,
                avgPeakAngle = s.avgPeakAngle, faults = s.faults,
            )
        },
        startedAt = outcome.startedAt, endedAt = outcome.endedAt,
        weightKg = settings.value?.bodyWeightKg, completed = completed,
    )
    fun setUserName(name: String) = viewModelScope.launch { c.settings.setUserName(name) }
    fun setBriefing(morning: Boolean, morningTime: String, evening: Boolean, eveningTime: String) =
        viewModelScope.launch { c.settings.setBriefing(morning, morningTime, evening, eveningTime) }

    val google = repo.google
    fun connectGoogle() = repo.connectGoogle()
    fun disconnectGoogle() = repo.disconnectGoogle()
    fun refreshGoogleStatus() = repo.refreshGoogleStatus()
    fun setGreeting(on: Boolean) = viewModelScope.launch { c.settings.setGreeting(on) }
    fun setAddressAs(value: String) = viewModelScope.launch { c.settings.setAddressAs(value) }
    fun setFollowUp(on: Boolean) = viewModelScope.launch { c.settings.setFollowUp(on) }
    fun setBargeIn(on: Boolean) = viewModelScope.launch { c.settings.setBargeIn(on) }
    fun setCloudStt(on: Boolean) = viewModelScope.launch { c.settings.setCloudStt(on) }
    fun setCloudTts(on: Boolean, voice: String?) = viewModelScope.launch { c.settings.setCloudTts(on, voice) }

    // aggiornamento automatico dell'app (data/AppUpdater.kt)
    val update = c.updater.state
    fun setAutoUpdate(on: Boolean) = viewModelScope.launch { c.settings.setAutoUpdate(on) }
    fun checkUpdate() = c.updater.check(manual = true)
    fun installUpdate() = c.updater.installNow()
    fun setTtsVoice(voice: String?, rate: Float, pitch: Float) = viewModelScope.launch { c.settings.setTtsVoice(voice, rate, pitch) }
    fun setBodyWeight(kg: Float?) = viewModelScope.launch { c.settings.setBodyWeight(kg) }
    fun canScheduleExactAlarms() = c.reminders.canScheduleExact()
    fun reminderCount(domain: String) = c.reminders.stored().count { it.domain == domain }
    fun setReminders(enabled: Boolean, leadMinutes: Int) =
        viewModelScope.launch { c.settings.setReminders(enabled, leadMinutes) }
    fun reconnect() = repo.reconnect()

    fun saveServer(url: String, token: String) = viewModelScope.launch { c.settings.setServer(url, token) }
    fun setAlwaysListening(on: Boolean) = viewModelScope.launch { c.settings.setAlwaysListening(on) }
    fun setWakeThreshold(v: Float) = viewModelScope.launch { c.settings.setWakeThreshold(v) }
    fun setTts(on: Boolean) = viewModelScope.launch { c.settings.setTtsEnabled(on) }
    fun setSpeakerVerification(on: Boolean) = viewModelScope.launch { c.settings.setSpeakerVerification(on) }
    fun setSpeakerThreshold(v: Float) = viewModelScope.launch { c.settings.setSpeakerThreshold(v) }
    fun setCommandSpeakerThreshold(v: Float) = viewModelScope.launch { c.settings.setCommandSpeakerThreshold(v) }
    fun clearVoiceProfile() = viewModelScope.launch { c.settings.clearVoiceProfile() }
}

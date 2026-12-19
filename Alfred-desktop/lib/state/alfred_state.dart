import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';

import '../core/settings.dart';
import '../core/util.dart';
import '../net/protocol.dart';
import '../net/socket.dart';

enum MsgStatus { pending, sent, delivered }

/// Un messaggio della chat (i campi che cambiano dopo l'arrivo sono modificabili).
class ChatMsg {
  ChatMsg({
    required this.id,
    required this.text,
    required this.fromMe,
    required this.ts,
    this.status = MsgStatus.sent,
    this.agent,
    this.suggestion,
    this.recipe,
    this.report,
    this.research,
    this.rating = 0,
    this.rateable = false,
  });

  final String id;
  final String text;
  final bool fromMe;
  final int ts;
  MsgStatus status;
  final String? agent;

  /// Proposta spontanea di Alfred con il pulsante "sì" (null = nessuna o già risposta).
  Json? suggestion;

  /// Card speciali: ricetta del cuoco, resoconto mensile, ricerca finita.
  final Json? recipe;
  final Json? report;
  Json? research;

  /// 👍 = 1, 👎 = -1, nessuno = 0. Si può votare solo se il server ha la traccia (rateable).
  int rating;
  bool rateable;
}

enum FlowStep { requesting, proposed, executing, done, failed }

/// Prenotazione del concierge o azione (evento in calendario, email): proposta → consenso → esecuzione.
class ConsentFlow {
  ConsentFlow(this.step, {Json? data, this.message = ''})
    : data = data ?? <String, dynamic>{};
  final FlowStep step;
  final Json data;
  final String message;
}

/// Richiesta con risposta asincrona (ricetta di un pasto, spiegazione di un esercizio).
class Fetch {
  Fetch(this.id, this.title, {this.data, this.error});
  final String id;
  final String title;
  final Json? data;
  final String? error;
  bool get loading => data == null && error == null;
}

/// Notifica da mostrare se la finestra non è in primo piano.
class Notice {
  Notice(this.title, this.body);
  final String title;
  final String body;
}

/// Stato condiviso di tutta l'app: è il corrispondente di AlfredRepository.kt.
class AlfredState extends ChangeNotifier {
  AlfredState(this.settings) {
    socket.state.addListener(_onConn);
    socket.problem.addListener(notifyListeners);
    _sub = socket.incoming.listen(_handle);
  }

  final Settings settings;
  final AlfredSocket socket = AlfredSocket();
  late final StreamSubscription<Envelope> _sub;

  final _errors = StreamController<String>.broadcast();
  Stream<String> get errors => _errors.stream;
  final _notices = StreamController<Notice>.broadcast();
  Stream<Notice> get notices => _notices.stream;
  final _authUrls = StreamController<String>.broadcast();
  Stream<String> get googleAuthUrls => _authUrls.stream;

  Conn get conn => socket.state.value;
  String? get problem => socket.problem.value;

  // ---------------------------------------------------------------- dati
  final List<ChatMsg> messages = [];
  String? typing;
  bool hasOlder = false;

  final Map<String, Json> plans = {};
  final Map<String, Json> proposals = {};
  final Set<String> _rejected = {};
  final Set<String> loading = {};

  List<Json> cards = [];
  String? conciergeCity;
  ConsentFlow? booking;
  ConsentFlow? action;
  Json? google;

  Fetch? recipe;
  Fetch? exercise;
  final Map<String, Json> _recipeCache = {};
  final Map<String, Json> _exerciseCache = {};
  final Map<String, String> _fetchKeys = {};

  Json? reports;
  Json? recipes;
  Json? body;
  Json? documents;
  Json? study;
  List<Json>? researches;
  Json? openResearch;
  int? _wantedResearch;
  List<Json>? projects;
  List<Json>? pantry;
  List<Json>? trips;
  List<Json>? shopping;

  final Map<String, int> _pendingRatings = {};

  // ---------------------------------------------------------------- avvio e server
  void start() {
    if (settings.configured) {
      socket.connect(settings.url, settings.token, settings.deviceId);
    } else {
      socket.problem.value =
          'Inserisci indirizzo del server e token nelle Impostazioni';
    }
  }

  Future<void> saveServer(String url, String token) async {
    await settings.setServer(url, token);
    _resetData();
    socket.connect(settings.url, settings.token, settings.deviceId);
  }

  void reconnect() => socket.reconnectNow();

  void _resetData() {
    messages.clear();
    plans.clear();
    proposals.clear();
    cards = [];
    researches = null;
    projects = null;
    pantry = null;
    trips = null;
    shopping = null;
    study = null;
    documents = null;
    recipes = null;
    reports = null;
    body = null;
    notifyListeners();
  }

  @override
  void dispose() {
    _sub.cancel();
    socket.dispose();
    _errors.close();
    _notices.close();
    _authUrls.close();
    super.dispose();
  }

  void _onConn() {
    notifyListeners();
    if (conn == Conn.connected) _syncOnConnect();
  }

  bool _send(String type, [Json? payload, String? id, String? offline]) {
    final ok = socket.send(Envelope(type, id: id, payload: payload));
    if (!ok && offline != null) _errors.add(offline);
    return ok;
  }

  void toast(String text) => _errors.add(text);

  void _syncOnConnect() {
    for (final m in messages) {
      if (m.status == MsgStatus.pending) m.status = MsgStatus.sent;
    }
    if (messages.isEmpty) {
      final now = DateTime.now();
      final midnight = DateTime(
        now.year,
        now.month,
        now.day,
      ).millisecondsSinceEpoch;
      _send(Msg.chatHistoryRequest, {'since': midnight, 'limit': 40});
    }
    for (final d in [Domain.nutrition, Domain.training]) {
      if (!plans.containsKey(d) && !proposals.containsKey(d)) requestPlan(d);
    }
    if (cards.isEmpty) requestConcierge();
    for (final t in [
      Msg.bodyRequest,
      Msg.shoppingRequest,
      Msg.tripRequest,
      Msg.pantryRequest,
      Msg.studyRequest,
      Msg.projectsRequest,
      Msg.researchRequest,
      Msg.recipesRequest,
      Msg.reportsRequest,
      Msg.documentsRequest,
      Msg.googleStatusRequest,
    ]) {
      _send(t);
    }
    notifyListeners();
  }

  // ---------------------------------------------------------------- chat
  void sendChat(String text) {
    final clean = text.trim();
    if (clean.isEmpty) return;
    final id = newId();
    final m = ChatMsg(
      id: id,
      text: clean,
      fromMe: true,
      ts: DateTime.now().millisecondsSinceEpoch,
      status: MsgStatus.pending,
    );
    messages.add(m);
    if (_send(Msg.chatMessage, {'text': clean, 'source': 'text'}, id))
      m.status = MsgStatus.sent;
    notifyListeners();
  }

  void answerSuggestion(ChatMsg m, bool accepted) {
    final s = m.suggestion;
    if (s == null) return;
    m.suggestion = null;
    _send(Msg.proactiveFeedback, {'id': s.s('id'), 'accepted': accepted});
    notifyListeners();
    if (accepted) {
      sendChat(s.s('accept'));
    } else if (s.s('decline').isNotEmpty) {
      sendChat(s.s('decline')); // es. «Non sono io» sugli allarmi di sicurezza
    }
  }

  /// 👍/👎 (di nuovo lo stesso = tolto). Il voto resta in coda se si sta riconnettendo.
  void rate(ChatMsg m, int rating, [String? comment]) {
    final c = comment?.trim();
    final value = (m.rating == rating && (c == null || c.isEmpty)) ? 0 : rating;
    m.rating = value;
    _pendingRatings[m.id] = value;
    _send(Msg.chatFeedback, {
      'id': m.id,
      'rating': value,
      'comment': (c == null || c.isEmpty) ? null : c,
    });
    notifyListeners();
  }

  void loadOlder() {
    final withTs = messages.where((m) => m.ts > 0).map((m) => m.ts);
    final oldest = withTs.isEmpty
        ? DateTime.now().millisecondsSinceEpoch
        : withTs.reduce((a, b) => a < b ? a : b);
    hasOlder = false;
    _send(Msg.chatHistoryRequest, {'before': oldest, 'limit': 20});
    notifyListeners();
  }

  void clearChat() => _send(
    Msg.chatClear,
    null,
    null,
    'Serve la connessione per iniziare una nuova conversazione',
  );

  // ---------------------------------------------------------------- programmi
  String _planKey(Json p) {
    final id = p.sn('id');
    if (id != null) return id;
    final copy = Map<String, dynamic>.of(p)..['status'] = 'proposed';
    return 'h${jsonEncode(copy).hashCode.toUnsigned(32)}';
  }

  void requestPlan(String domain, {bool regenerate = false}) {
    loading.add(domain);
    _send(Msg.planRequest, {'domain': domain, 'regenerate': regenerate});
    Timer(Duration(seconds: regenerate ? 120 : 20), () {
      if (loading.remove(domain)) notifyListeners();
    });
    notifyListeners();
  }

  void _receivePlan(Json p) {
    final id = _planKey(p);
    final plan = Map<String, dynamic>.of(p)..['id'] = id;
    final domain = plan.s('domain');
    loading.remove(domain);
    if (plans[domain]?.s('id') == id) {
      plans[domain] = plan..['status'] = 'active';
    } else if (plan.s('status') == 'active') {
      plans[domain] = plan;
      proposals.remove(domain);
    } else if (_rejected.contains(id) || proposals[domain]?.s('id') == id) {
      // già vista
    } else {
      proposals[domain] = plan;
      _notices.add(
        Notice(
          Domain.label(domain),
          'Nuovo programma da confermare: ${plan.s('title', 'programma')}',
        ),
      );
    }
    notifyListeners();
  }

  /// "Avvia programma": i promemoria li programma il telefono, quando riceve il programma attivo.
  void confirmPlan(String domain) {
    final p = proposals.remove(domain);
    if (p == null) return;
    plans[domain] = Map<String, dynamic>.of(p)..['status'] = 'active';
    _send(Msg.planConfirm, {
      'domain': domain,
      'planId': p.s('id'),
      'accepted': true,
      'localReminders': true,
      'leadMinutes': 0,
      'reminders': <Json>[],
    });
    notifyListeners();
  }

  void rejectPlan(String domain) {
    final p = proposals.remove(domain);
    if (p == null) return;
    _rejected.add(p.s('id'));
    _send(Msg.planConfirm, {
      'domain': domain,
      'planId': p.s('id'),
      'accepted': false,
    });
    notifyListeners();
  }

  void deletePlan(String domain) {
    plans.remove(domain);
    proposals.remove(domain);
    _send(
      Msg.planDelete,
      {'domain': domain},
      null,
      'Lo elimino sul server appena sei collegato',
    );
    notifyListeners();
  }

  String _itemKey(Json item) => '${item.s('title')}|${item.s('detail')}';

  void requestRecipe(Json item) {
    final key = _itemKey(item);
    final cached = _recipeCache[key];
    final title = item.s('title');
    if (cached != null) {
      recipe = Fetch('cache', title, data: cached);
      notifyListeners();
      return;
    }
    final id = newId();
    recipe = Fetch(id, title);
    final kcal = item.iN('kcal') ?? _kcalFromTag(item.sn('tag'));
    if (!_send(Msg.recipeRequest, {
      'title': title,
      'detail': item.sn('detail'),
      'kcal': kcal,
    }, id)) {
      recipe = Fetch(id, title, error: 'Serve la connessione al server');
    } else {
      _fetchKeys[id] = key;
      Timer(const Duration(seconds: 60), () {
        if (recipe?.id == id && recipe!.loading) {
          recipe = Fetch(
            id,
            title,
            error: 'Il server non ha risposto, riprova',
          );
          notifyListeners();
        }
      });
    }
    notifyListeners();
  }

  void requestExercise(Json item) {
    final key = _itemKey(item);
    final cached = _exerciseCache[key];
    final title = item.s('title');
    if (cached != null) {
      exercise = Fetch('cache', title, data: cached);
      notifyListeners();
      return;
    }
    final id = newId();
    exercise = Fetch(id, title);
    if (!_send(Msg.exerciseRequest, {
      'title': title,
      'detail': item.sn('detail') ?? item.sn('tag'),
    }, id)) {
      exercise = Fetch(id, title, error: 'Serve la connessione al server');
    } else {
      _fetchKeys[id] = key;
      Timer(const Duration(seconds: 60), () {
        if (exercise?.id == id && exercise!.loading) {
          exercise = Fetch(
            id,
            title,
            error: 'Il server non ha risposto, riprova',
          );
          notifyListeners();
        }
      });
    }
    notifyListeners();
  }

  void dismissRecipe() {
    recipe = null;
    notifyListeners();
  }

  void dismissExercise() {
    exercise = null;
    notifyListeners();
  }

  static int? _kcalFromTag(String? tag) {
    if (tag == null) return null;
    final m = RegExp(r'(\d{2,4})\s*kcal', caseSensitive: false).firstMatch(tag);
    return m == null ? null : int.tryParse(m.group(1)!);
  }

  // ---------------------------------------------------------------- peso e BMI
  void updateBody(Json u) => _send(
    Msg.bodyUpdate,
    u,
    null,
    'Serve la connessione per salvare peso e altezza',
  );

  // ---------------------------------------------------------------- concierge
  void requestConcierge({String? type, String? city, String? query}) {
    loading.add(Domain.concierge);
    final saved = settings.conciergeCity;
    _send(Msg.conciergeRequest, {
      'type': type,
      'city': city ?? (saved.isEmpty ? null : saved),
      'query': (query == null || query.trim().isEmpty) ? null : query.trim(),
    });
    notifyListeners();
  }

  Future<void> setConciergeCity(String city) async {
    await settings.setConciergeCity(city);
    requestConcierge(city: city.trim().isEmpty ? null : city.trim());
  }

  void requestBooking(Json card, Json req) {
    booking = ConsentFlow(
      FlowStep.requesting,
      data: {'title': card.s('title')},
    );
    if (!_send(Msg.conciergeBook, req)) {
      booking = ConsentFlow(
        FlowStep.failed,
        message: 'Serve la connessione al server per prenotare',
      );
    }
    notifyListeners();
  }

  /// Unico punto che invia consent = true per le prenotazioni: solo dal pulsante di conferma.
  void confirmBooking() {
    final b = booking;
    if (b == null || b.step != FlowStep.proposed) return;
    booking = ConsentFlow(FlowStep.executing, data: b.data);
    _send(Msg.conciergeBookConfirm, {
      'proposalId': b.data.s('proposalId'),
      'consent': true,
    });
    notifyListeners();
  }

  void cancelBooking() {
    final b = booking;
    if (b != null && b.data.sn('proposalId') != null) {
      _send(Msg.conciergeBookCancel, {'proposalId': b.data.s('proposalId')});
    }
    booking = null;
    notifyListeners();
  }

  // ---------------------------------------------------------------- azioni con consenso
  /// Unico punto che invia consent = true per eventi ed email: solo dal pulsante "Conferma".
  void confirmAction() {
    final a = action;
    if (a == null || a.step != FlowStep.proposed) return;
    action = ConsentFlow(FlowStep.executing, data: a.data);
    if (!_send(Msg.actionConfirm, {
      'proposalId': a.data.s('proposalId'),
      'consent': true,
    })) {
      action = ConsentFlow(
        FlowStep.failed,
        message: 'Serve la connessione al server per confermare',
      );
    }
    notifyListeners();
  }

  void cancelAction() {
    final a = action;
    if (a != null && a.data.sn('proposalId') != null) {
      _send(Msg.actionCancel, {'proposalId': a.data.s('proposalId')});
    }
    action = null;
    notifyListeners();
  }

  void dismissAction() {
    action = null;
    notifyListeners();
  }

  // ---------------------------------------------------------------- Google
  void connectGoogle() =>
      _send(Msg.googleConnect, null, null, 'Serve la connessione al server');
  void disconnectGoogle() =>
      _send(Msg.googleDisconnect, null, null, 'Serve la connessione al server');
  void refreshGoogle() => _send(Msg.googleStatusRequest);

  // ---------------------------------------------------------------- sezioni condivise
  void request(String type) => _send(type);

  void generateReport([String? month]) => _send(
    Msg.reportGenerate,
    {'month': month},
    null,
    'Serve la connessione per preparare il resoconto',
  );

  void recipeOp(String op, int id) => _send(
    Msg.recipesUpdate,
    {'op': op, 'id': id},
    null,
    'Serve la connessione per il ricettario',
  );

  void saveNewRecipe(Json r) {
    final copy = Map<String, dynamic>.of(r)..remove('requestId');
    _send(
      Msg.recipesUpdate,
      {'op': 'add', 'recipe': copy},
      null,
      'Serve la connessione per il ricettario',
    );
  }

  bool saveDocument(Json doc) => _send(
    Msg.documentsUpdate,
    {'op': 'save', 'doc': clean(doc)},
    null,
    'Serve la connessione per salvare',
  );

  bool deleteDocument(int id) => _send(
    Msg.documentsUpdate,
    {'op': 'delete', 'id': id},
    null,
    'Serve la connessione per eliminare',
  );

  bool studyUpdate(Json u) => _send(
    Msg.studyUpdate,
    u,
    null,
    'Serve la connessione per salvare i progressi',
  );

  bool projectUpdate(Json u) => _send(
    Msg.projectsUpdate,
    u,
    null,
    'Serve la connessione per aggiornare il progetto',
  );

  bool pantryUpdate(Json u) => _send(
    Msg.pantryUpdate,
    u,
    null,
    'Serve la connessione per aggiornare la dispensa',
  );

  bool shoppingUpdate(Json u) {
    final op = u.s('op');
    if (op == 'check' || op == 'uncheck') {
      for (final it in shopping ?? <Json>[]) {
        if (it.iN('id') == u.iN('id')) it['checked'] = op == 'check';
      }
      notifyListeners();
    }
    if (op == 'from_plan') loading.add(Domain.shopping);
    return _send(
      Msg.shoppingUpdate,
      u,
      null,
      'Serve la connessione per aggiornare la lista',
    );
  }

  bool tripUpdate(Json u) {
    final op = u.s('op');
    if (op == 'check' || op == 'uncheck') {
      for (final t in trips ?? <Json>[]) {
        if (t.iN('id') != u.iN('tripId')) continue;
        t['checklist'] = t.objs('checklist').map((c) {
          if (c.iN('id') == u.iN('id')) c['checked'] = op == 'check';
          return c;
        }).toList();
      }
      notifyListeners();
    }
    return _send(
      Msg.tripUpdate,
      u,
      null,
      'Serve la connessione per aggiornare il viaggio',
    );
  }

  // ---------------------------------------------------------------- ricerche
  void showResearch(int id) {
    _wantedResearch = id;
    _send(
      Msg.researchGet,
      {'id': id},
      null,
      'Serve la connessione per aprire la ricerca',
    );
  }

  void closeResearch() {
    _wantedResearch = null;
    openResearch = null;
    notifyListeners();
  }

  void researchOp(int id, String op) {
    _send(
      Msg.researchUpdate,
      {'id': id, 'op': op},
      null,
      'Serve la connessione',
    );
    if (op == 'delete' && _wantedResearch == id) closeResearch();
  }

  void _upsertResearch(Json r) {
    final light = Map<String, dynamic>.of(r)
      ..remove('report')
      ..remove('sourceList');
    final list = researches ?? <Json>[];
    final i = list.indexWhere((x) => x.iN('id') == r.iN('id'));
    if (i >= 0) {
      list[i] = light;
    } else {
      list.insert(0, light);
    }
    researches = list;
    if (r['report'] != null && _wantedResearch == r.iN('id')) openResearch = r;
  }

  // ---------------------------------------------------------------- messaggi dal server
  void _setStatus(String id, MsgStatus st) {
    for (final m in messages) {
      if (m.id == id && m.status.index < st.index) m.status = st;
    }
  }

  void _addCard(Envelope env, ChatMsg m) {
    if (messages.any((x) => x.id == env.id)) return;
    messages.add(m);
  }

  void _handle(Envelope env) {
    final p = env.payload;
    switch (env.type) {
      case Msg.chatReply:
        typing = null;
        final replyTo = p.sn('replyTo');
        if (replyTo != null) _setStatus(replyTo, MsgStatus.delivered);
        if (!messages.any((m) => m.id == env.id)) {
          messages.add(
            ChatMsg(
              id: env.id,
              text: p.s('text'),
              fromMe: false,
              ts: env.ts,
              agent: p.sn('agent'),
              suggestion: p.objN('suggestion'),
              rateable: p.b('rateable'),
            ),
          );
          _notices.add(Notice(capitalize(p.s('agent', 'Alfred')), p.s('text')));
        }
      case Msg.chatTyping:
        typing = p.b('typing') ? p.s('agent', 'Alfred') : null;
      case Msg.chatAck:
        _setStatus(p.s('id'), MsgStatus.delivered);
      case Msg.chatCleared:
        messages.clear();
        hasOlder = false;
      case Msg.chatHistory:
        hasOlder = p.b('hasMore');
        final known = messages.map((m) => m.id).toSet();
        final fromServer = {for (final h in p.objs('messages')) h.s('id'): h};
        final restored = p
            .objs('messages')
            .where((h) => !known.contains(h.s('id')))
            .map(
              (h) => ChatMsg(
                id: h.s('id'),
                text: h.s('text'),
                fromMe: h.b('fromMe'),
                ts: h.i('ts'),
                agent: h.sn('agent'),
                rateable: h.b('rateable'),
                rating: h.i('rating'),
              ),
            );
        for (final m in messages) {
          final s = fromServer[m.id];
          if (s != null) {
            m.rateable = s.b('rateable');
            m.rating = _pendingRatings[m.id] ?? s.i('rating');
          }
        }
        messages.insertAll(0, restored);
      case Msg.chatFeedbackResult:
        final id = p.s('id');
        final rating = p.i('rating');
        final ok = p.b('ok');
        if (_pendingRatings[id] == rating || !ok) {
          _pendingRatings.remove(id);
        } else if (_pendingRatings.containsKey(id)) {
          break; // conferma di un clic precedente: vale l'ultimo
        }
        for (final m in messages.where((m) => m.id == id)) {
          m.rating = ok ? rating : 0;
          m.rateable = ok;
        }
        if (!ok) _errors.add('Questa risposta non si può valutare');
      case Msg.planData:
        _receivePlan(p);
      case Msg.planEmpty:
        loading.remove(p.s('domain'));
      case Msg.planDeleted:
        plans.remove(p.s('domain'));
        proposals.remove(p.s('domain'));
      case Msg.conciergeCards:
        cards = p.objs('cards');
        conciergeCity = p.sn('city') ?? conciergeCity;
        loading.remove(Domain.concierge);
      case Msg.conciergeProposal:
        booking = ConsentFlow(FlowStep.proposed, data: p);
        _notices.add(Notice('Prenotazione da confermare', p.s('summary')));
      case Msg.conciergeBookingResult:
        booking = p.s('status') == 'cancelled'
            ? null
            : ConsentFlow(FlowStep.done, data: p, message: p.s('message'));
      case Msg.actionProposal:
        action = ConsentFlow(FlowStep.proposed, data: p);
        _notices.add(
          Notice(
            p.s('title', 'Azione da confermare'),
            '${p.s('summary')} — apri Alfred per confermare',
          ),
        );
      case Msg.actionResult:
        final st = p.s('status');
        action = st == 'cancelled'
            ? null
            : ConsentFlow(
                st == 'failed' ? FlowStep.failed : FlowStep.done,
                data: p,
                message: p.s('message'),
              );
      case Msg.googleStatus:
        google = p;
      case Msg.googleAuthUrl:
        _authUrls.add(p.s('url'));
      case Msg.recipeData:
        final rid = p.sn('requestId');
        if (rid != null) {
          final rkey = _fetchKeys.remove(rid);
          if (rkey != null) _recipeCache[rkey] = p;
        }
        if (recipe != null && recipe!.loading && recipe!.id == rid)
          recipe = Fetch(rid!, recipe!.title, data: p);
      case Msg.exerciseData:
        final xid = p.sn('requestId');
        if (xid != null) {
          final xkey = _fetchKeys.remove(xid);
          if (xkey != null) _exerciseCache[xkey] = p;
        }
        if (exercise != null && exercise!.loading && exercise!.id == xid) {
          exercise = Fetch(xid!, exercise!.title, data: p);
        }
      case Msg.recipesData:
        recipes = p;
      case Msg.recipeCard:
        _addCard(
          env,
          ChatMsg(
            id: env.id,
            text: p.s('title'),
            fromMe: false,
            ts: env.ts,
            agent: 'Ricetta',
            recipe: p,
          ),
        );
      case Msg.reportsData:
        reports = p;
      case Msg.reportCard:
        _addCard(
          env,
          ChatMsg(
            id: env.id,
            text: p.s('title'),
            fromMe: false,
            ts: env.ts,
            agent: 'Resoconto',
            report: p,
          ),
        );
        _notices.add(Notice('Resoconto pronto', p.s('title')));
        _send(Msg.reportsRequest);
      case Msg.bodyData:
        body = p;
      case Msg.shoppingData:
        shopping = p.objs('items');
        loading.remove(Domain.shopping);
      case Msg.pantryData:
        pantry = p.objs('items');
      case Msg.tripData:
        trips = p.objs('trips');
        loading.remove(Domain.trip);
      case Msg.studyData:
        study = p;
      case Msg.documentsData:
        documents = p;
      case Msg.documentsReminder:
        _errors.add('🪪 ${p.s('title')}');
        _notices.add(Notice(p.s('title'), p.s('text')));
        _send(Msg.documentsRequest);
      case Msg.projectsData:
        projects = p.objs('projects');
      case Msg.researchList:
        researches = p.objs('researches');
      case Msg.researchItem:
        _upsertResearch(p);
      case Msg.researchCard:
        _upsertResearch(p);
        final card = ChatMsg(
          id: env.id,
          text: p.s('title', p.s('question')),
          fromMe: false,
          ts: env.ts,
          agent: 'Ricerca',
          research: p,
        );
        _addCard(env, card);
        _notices.add(Notice('Ricerca pronta', p.s('title', p.s('question'))));
      case Msg.error:
        final domain = p.sn('domain');
        final message = p.s('message', 'Errore');
        if (domain == Domain.concierge &&
            booking != null &&
            booking!.step != FlowStep.done) {
          booking = ConsentFlow(FlowStep.failed, message: message);
        } else if (domain == 'exercise' &&
            exercise != null &&
            exercise!.loading) {
          exercise = Fetch(exercise!.id, exercise!.title, error: message);
        } else if (domain == 'recipe' && recipe != null && recipe!.loading) {
          recipe = Fetch(recipe!.id, recipe!.title, error: message);
        } else {
          if (domain != null) loading.remove(domain);
          typing = null;
          _errors.add(message);
        }
      case Msg.ping:
        _send(Msg.pong);
        return;
      default:
        return;
    }
    notifyListeners();
  }
}

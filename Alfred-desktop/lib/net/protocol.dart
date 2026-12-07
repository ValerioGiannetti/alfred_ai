import 'dart:convert';

import '../core/util.dart';

/// Tipi dei messaggi: gli stessi dell'app Android (net/Protocol.kt) e del server (protocol.py).
class Msg {
  // client → server
  static const chatMessage = 'chat.message';
  static const chatHistoryRequest = 'chat.history.request';
  static const chatClear = 'chat.clear';
  static const chatFeedback = 'chat.feedback';
  static const proactiveFeedback = 'proactive.feedback';
  static const planRequest = 'plan.request';
  static const planConfirm = 'plan.confirm';
  static const planDelete = 'plan.delete';
  static const conciergeRequest = 'concierge.request';
  static const conciergeBook = 'concierge.book';
  static const conciergeBookConfirm = 'concierge.book.confirm';
  static const conciergeBookCancel = 'concierge.book.cancel';
  static const actionConfirm = 'action.confirm';
  static const actionCancel = 'action.cancel';
  static const googleConnect = 'google.connect';
  static const googleDisconnect = 'google.disconnect';
  static const googleStatusRequest = 'google.status.request';
  static const recipeRequest = 'recipe.request';
  static const exerciseRequest = 'exercise.request';
  static const recipesRequest = 'recipes.request';
  static const recipesUpdate = 'recipes.update';
  static const reportsRequest = 'reports.request';
  static const reportGenerate = 'report.generate';
  static const bodyRequest = 'body.request';
  static const bodyUpdate = 'body.update';
  static const shoppingRequest = 'shopping.request';
  static const shoppingUpdate = 'shopping.update';
  static const pantryRequest = 'pantry.request';
  static const pantryUpdate = 'pantry.update';
  static const tripRequest = 'trip.request';
  static const tripUpdate = 'trip.update';
  static const studyRequest = 'study.request';
  static const studyUpdate = 'study.update';
  static const documentsRequest = 'documents.request';
  static const documentsUpdate = 'documents.update';
  static const projectsRequest = 'projects.request';
  static const projectsUpdate = 'projects.update';
  static const researchRequest = 'research.request';
  static const researchGet = 'research.get';
  static const researchUpdate = 'research.update';
  static const pong = 'pong';

  // server → client
  static const chatReply = 'chat.reply';
  static const chatTyping = 'chat.typing';
  static const chatAck = 'chat.ack';
  static const chatHistory = 'chat.history';
  static const chatCleared = 'chat.cleared';
  static const chatFeedbackResult = 'chat.feedback.result';
  static const planData = 'plan.data';
  static const planEmpty = 'plan.empty';
  static const planDeleted = 'plan.deleted';
  static const conciergeCards = 'concierge.cards';
  static const conciergeProposal = 'concierge.booking.proposal';
  static const conciergeBookingResult = 'concierge.booking.result';
  static const actionProposal = 'action.proposal';
  static const actionResult = 'action.result';
  static const googleAuthUrl = 'google.auth_url';
  static const googleStatus = 'google.status';
  static const recipeData = 'recipe.data';
  static const exerciseData = 'exercise.data';
  static const recipesData = 'recipes.data';
  static const recipeCard = 'recipe.card';
  static const reportsData = 'reports.data';
  static const reportCard = 'report.card';
  static const bodyData = 'body.data';
  static const shoppingData = 'shopping.data';
  static const pantryData = 'pantry.data';
  static const tripData = 'trip.data';
  static const studyData = 'study.data';
  static const documentsData = 'documents.data';
  static const documentsReminder = 'documents.reminder';
  static const projectsData = 'projects.data';
  static const researchList = 'research.list';
  static const researchItem = 'research.item';
  static const researchCard = 'research.card';
  static const error = 'error';
  static const ping = 'ping';
}

class Domain {
  static const nutrition = 'nutrition';
  static const training = 'training';
  static const concierge = 'concierge';
  static const shopping = 'shopping';
  static const trip = 'trip';

  static String label(String d) => switch (d) {
    nutrition => 'Nutrizionista',
    training => 'Personal Trainer',
    concierge => 'Concierge',
    _ => d,
  };
}

/// Un frame del WebSocket: { type, id, ts, payload }.
class Envelope {
  final String type;
  final String id;
  final int ts;
  final Json payload;

  Envelope(this.type, {String? id, int? ts, Json? payload})
    : id = id ?? newId(),
      ts = ts ?? DateTime.now().millisecondsSinceEpoch,
      payload = clean(payload ?? <String, dynamic>{});

  factory Envelope.fromJson(Json j) => Envelope(
    j.s('type'),
    id: j.sn('id') ?? newId(),
    ts: j.iN('ts') ?? DateTime.now().millisecondsSinceEpoch,
    payload: j.obj('payload'),
  );

  String encode() =>
      jsonEncode({'type': type, 'id': id, 'ts': ts, 'payload': payload});
}

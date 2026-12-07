import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter/foundation.dart';

import 'protocol.dart';

enum Conn { disconnected, connecting, connected }

/// WebSocket verso il server di Alfred, come AlfredSocket.kt:
///  - riconnessione automatica con attesa crescente (1 s → 30 s) e un po' di casualità;
///  - coda dei messaggi in uscita mentre si è offline (partono appena torna la connessione);
///  - ping ogni 20 secondi per tenere viva la connessione.
class AlfredSocket {
  final ValueNotifier<Conn> state = ValueNotifier(Conn.disconnected);

  /// Ultimo problema di connessione da mostrare (null = nessuno).
  final ValueNotifier<String?> problem = ValueNotifier(null);

  final _incoming = StreamController<Envelope>.broadcast();
  Stream<Envelope> get incoming => _incoming.stream;

  static const _maxOutbox = 100;
  final List<String> _outbox = [];

  WebSocket? _ws;
  String _url = '';
  String _token = '';
  String _deviceId = '';
  int _gen = 0;
  int _attempt = 0;
  Timer? _retry;

  void connect(String url, String token, String deviceId) {
    _url = url.trim();
    _token = token.trim();
    _deviceId = deviceId;
    reconnectNow();
  }

  void reconnectNow() {
    _attempt = 0;
    _retry?.cancel();
    _closeCurrent();
    _open();
  }

  /// Invia subito se connesso, altrimenti mette in coda. Ritorna true se è partito adesso.
  bool send(Envelope e) {
    final text = e.encode();
    final ws = _ws;
    if (ws != null && state.value == Conn.connected) {
      try {
        ws.add(text);
        return true;
      } catch (_) {
        // finisce in coda e parte alla prossima connessione
      }
    }
    if (_outbox.length >= _maxOutbox) _outbox.removeAt(0);
    _outbox.add(text);
    return false;
  }

  void dispose() {
    _retry?.cancel();
    _closeCurrent();
    _incoming.close();
  }

  void _closeCurrent() {
    final ws = _ws;
    _ws = null;
    if (ws != null) {
      try {
        ws.close(1000, 'reconfigure');
      } catch (_) {}
    }
  }

  Future<void> _open() async {
    final gen = ++_gen;
    if (!(_url.startsWith('wss://') || _url.startsWith('ws://'))) {
      state.value = Conn.disconnected;
      problem.value = _url.isEmpty
          ? 'Inserisci l\'indirizzo del server nelle Impostazioni'
          : 'Indirizzo del server non valido: deve iniziare con wss://';
      return;
    }
    state.value = Conn.connecting;
    try {
      final uri = Uri.parse(_url);
      final target = uri.replace(
        queryParameters: {...uri.queryParameters, 'deviceId': _deviceId},
      );
      final ws = await WebSocket.connect(
        target.toString(),
        headers: {if (_token.isNotEmpty) 'Authorization': 'Bearer $_token'},
      ).timeout(const Duration(seconds: 15));
      if (gen != _gen) {
        ws.close(1000);
        return;
      }
      ws.pingInterval = const Duration(seconds: 20);
      _ws = ws;
      _attempt = 0;
      problem.value = null;
      state.value = Conn.connected;
      _flush(ws);
      ws.listen(
        (data) {
          if (gen != _gen || data is! String) return;
          try {
            final j = jsonDecode(data);
            if (j is Map)
              _incoming.add(Envelope.fromJson(j.cast<String, dynamic>()));
          } catch (_) {
            // frame non valido: ignorato
          }
        },
        onDone: () {
          if (gen != _gen) return;
          _ws = null;
          state.value = Conn.disconnected;
          if (ws.closeCode == 4401) {
            problem.value = 'Token non valido: controllalo nelle Impostazioni';
          } else {
            _scheduleReconnect();
          }
        },
        onError: (Object _) {
          if (gen != _gen) return;
          _ws = null;
          state.value = Conn.disconnected;
          _scheduleReconnect();
        },
        cancelOnError: true,
      );
    } catch (e) {
      if (gen != _gen) return;
      state.value = Conn.disconnected;
      problem.value = 'Server non raggiungibile, riprovo…';
      _scheduleReconnect();
    }
  }

  void _flush(WebSocket ws) {
    while (_outbox.isNotEmpty) {
      try {
        ws.add(_outbox.first);
      } catch (_) {
        break;
      }
      _outbox.removeAt(0);
    }
  }

  void _scheduleReconnect() {
    _retry?.cancel();
    final backoff = min(30000, 1000 * (1 << min(_attempt, 6)));
    final wait = backoff + Random().nextInt(500);
    _attempt++;
    _retry = Timer(Duration(milliseconds: wait), () => _open());
  }
}

import 'package:alfred_desktop/core/util.dart';
import 'package:alfred_desktop/net/protocol.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('id dei messaggi in formato UUID v4', () {
    final id = newId();
    expect(
      RegExp(
        r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$',
      ).hasMatch(id),
      isTrue,
    );
    expect(newId(), isNot(id));
  });

  test('lettura tollerante dei campi', () {
    final Json j = {
      'n': 3.0,
      's': 5,
      'l': ['a', null, 'b'],
      'o': {'x': 1},
      'nil': null,
    };
    expect(j.i('n'), 3);
    expect(j.s('s'), '5');
    expect(j.sn('nil'), isNull);
    expect(j.strs('l'), ['a', 'b']);
    expect(j.obj('o').i('x'), 1);
    expect(j.objs('o'), isEmpty);
    expect(j.b('manca', true), isTrue);
  });

  test('envelope: andata e ritorno, senza i campi nulli', () {
    final e = Envelope(
      Msg.chatMessage,
      payload: {'text': 'ciao', 'agent': null},
    );
    expect(e.payload.containsKey('agent'), isFalse);
    final back = Envelope.fromJson({
      'type': 'chat.reply',
      'id': 'x',
      'ts': 5,
      'payload': {'text': 'ok'},
    });
    expect(back.type, Msg.chatReply);
    expect(back.payload.s('text'), 'ok');
    expect(e.encode(), contains('"type":"chat.message"'));
  });

  test('date in italiano', () {
    expect(isoDay('2026-12-05'), startsWith('sab 5 dic'));
    expect(monthName('2026-11'), 'novembre 2026');
    expect(safeFileName('a/b:c?'), 'abc');
    expect(euro(12.5), '12,50 €');
  });
}

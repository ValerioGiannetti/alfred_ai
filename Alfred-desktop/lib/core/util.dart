import 'dart:math';

/// Oggetto JSON come arriva dal server.
typedef Json = Map<String, dynamic>;

final _rnd = Random.secure();

/// UUID v4, come gli id dei messaggi dell'app Android.
String newId() {
  final b = List<int>.generate(16, (_) => _rnd.nextInt(256));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  String h(int i) => b[i].toRadixString(16).padLeft(2, '0');
  final s = List.generate(16, h).join();
  return '${s.substring(0, 8)}-${s.substring(8, 12)}-${s.substring(12, 16)}-'
      '${s.substring(16, 20)}-${s.substring(20)}';
}

/// Lettura tollerante dei campi: il server può omettere i valori nulli.
extension JsonX on Json {
  String s(String k, [String d = '']) {
    final v = this[k];
    if (v == null) return d;
    return v is String ? v : v.toString();
  }

  String? sn(String k) {
    final v = this[k];
    if (v == null) return null;
    final t = v is String ? v : v.toString();
    return t.isEmpty ? null : t;
  }

  int i(String k, [int d = 0]) => iN(k) ?? d;

  int? iN(String k) {
    final v = this[k];
    if (v is int) return v;
    if (v is num) return v.toInt();
    if (v is String) return int.tryParse(v);
    return null;
  }

  double? dN(String k) {
    final v = this[k];
    if (v is num) return v.toDouble();
    if (v is String) return double.tryParse(v);
    return null;
  }

  bool b(String k, [bool d = false]) {
    final v = this[k];
    return v is bool ? v : d;
  }

  Json obj(String k) {
    final v = this[k];
    return v is Map ? v.cast<String, dynamic>() : <String, dynamic>{};
  }

  Json? objN(String k) {
    final v = this[k];
    return v is Map ? v.cast<String, dynamic>() : null;
  }

  List<Json> objs(String k) {
    final v = this[k];
    if (v is! List) return <Json>[];
    return v.whereType<Map>().map((e) => e.cast<String, dynamic>()).toList();
  }

  List<num> nums(String k) {
    final v = this[k];
    if (v is! List) return <num>[];
    return v.whereType<num>().toList();
  }

  List<String> strs(String k) {
    final v = this[k];
    if (v is! List) return <String>[];
    return v.where((e) => e != null).map((e) => e.toString()).toList();
  }
}

/// Toglie le chiavi nulle (come `explicitNulls = false` dell'app Android).
Json clean(Json m) => Map.of(m)..removeWhere((_, v) => v == null);

// ---------------------------------------------------------------- date in italiano

const _months = [
  'gen',
  'feb',
  'mar',
  'apr',
  'mag',
  'giu',
  'lug',
  'ago',
  'set',
  'ott',
  'nov',
  'dic',
];
const _monthsLong = [
  'gennaio',
  'febbraio',
  'marzo',
  'aprile',
  'maggio',
  'giugno',
  'luglio',
  'agosto',
  'settembre',
  'ottobre',
  'novembre',
  'dicembre',
];
const _weekdays = ['lun', 'mar', 'mer', 'gio', 'ven', 'sab', 'dom'];

String two(int n) => n.toString().padLeft(2, '0');

String hhmm(int ms) {
  if (ms <= 0) return '';
  final d = DateTime.fromMillisecondsSinceEpoch(ms);
  return '${two(d.hour)}:${two(d.minute)}';
}

/// "5 dic" (con l'anno se non è quello in corso).
String dayMonth(DateTime d) {
  final now = DateTime.now();
  final y = d.year == now.year ? '' : ' ${d.year}';
  return '${d.day} ${_months[d.month - 1]}$y';
}

String dateMs(int ms) =>
    ms <= 0 ? '' : dayMonth(DateTime.fromMillisecondsSinceEpoch(ms));

/// "2026-12-05" → DateTime (null se non valida).
DateTime? parseDay(String? s) {
  if (s == null || s.length < 10) return null;
  return DateTime.tryParse(s.substring(0, 10));
}

/// "2026-12-05" → "sab 5 dic".
String isoDay(String? s) {
  final d = parseDay(s);
  if (d == null) return s ?? '';
  return '${_weekdays[d.weekday - 1]} ${dayMonth(d)}';
}

String isoDate(DateTime d) => '${d.year}-${two(d.month)}-${two(d.day)}';

/// "2026-11" → "novembre 2026".
String monthName(String ym) {
  final p = ym.split('-');
  if (p.length < 2) return ym;
  final m = int.tryParse(p[1]) ?? 0;
  if (m < 1 || m > 12) return ym;
  return '${_monthsLong[m - 1]} ${p[0]}';
}

String euro(double? v) {
  if (v == null) return '';
  return '${v.toStringAsFixed(2).replaceAll('.', ',')} €';
}

String capitalize(String s) =>
    s.isEmpty ? s : s[0].toUpperCase() + s.substring(1);

/// Nome di file sicuro per Windows.
String safeFileName(String s, [String fallback = 'file']) {
  final t = s.replaceAll(RegExp(r'[<>:"/\\|?*\x00-\x1f]'), '').trim();
  return t.isEmpty ? fallback : (t.length > 80 ? t.substring(0, 80) : t);
}

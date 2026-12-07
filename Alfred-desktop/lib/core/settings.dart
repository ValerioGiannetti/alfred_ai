import 'package:shared_preferences/shared_preferences.dart';

import 'util.dart';

/// Preferenze salvate sul PC (in Windows: nel registro/AppData dell'utente).
class Settings {
  static const defaultUrl = 'wss://alfred-ai-be.duckdns.org/ws/agent';

  final SharedPreferences _p;
  Settings._(this._p);

  static Future<Settings> load() async {
    final p = await SharedPreferences.getInstance();
    final s = Settings._(p);
    if ((p.getString('deviceId') ?? '').isEmpty) {
      await p.setString('deviceId', 'desktop-${newId().substring(0, 8)}');
    }
    return s;
  }

  String get url => _p.getString('url') ?? defaultUrl;
  String get token => _p.getString('token') ?? '';
  String get deviceId => _p.getString('deviceId') ?? 'desktop';
  bool get notifications => _p.getBool('notifications') ?? true;
  String get conciergeCity => _p.getString('conciergeCity') ?? '';
  bool get configured => token.isNotEmpty && url.isNotEmpty;

  Future<void> setServer(String url, String token) async {
    await _p.setString('url', url.trim());
    await _p.setString('token', token.trim());
  }

  Future<void> setNotifications(bool on) => _p.setBool('notifications', on);
  Future<void> setConciergeCity(String c) =>
      _p.setString('conciergeCity', c.trim());
}

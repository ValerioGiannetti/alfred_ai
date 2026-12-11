import 'dart:async';

import 'package:flutter/material.dart';
import 'package:local_notifier/local_notifier.dart';
import 'package:window_manager/window_manager.dart';

import '../net/protocol.dart';
import '../net/socket.dart';
import '../state/alfred_state.dart';
import 'screens/chat_screen.dart';
import 'screens/concierge_screen.dart';
import 'screens/documents_screen.dart';
import 'screens/plan_screen.dart';
import 'screens/projects_screen.dart';
import 'screens/recipes_screen.dart';
import 'screens/reports_screen.dart';
import 'screens/research_screen.dart';
import 'screens/settings_screen.dart';
import 'screens/shopping_screen.dart';
import 'screens/study_screen.dart';
import 'screens/trips_screen.dart';
import 'theme.dart';
import 'widgets/cards.dart';
import 'widgets/common.dart';

enum Group { top, health, home, knowledge, bottom }

const _groupTitle = {
  Group.health: 'Salute',
  Group.home: 'Casa e famiglia',
  Group.knowledge: 'Sapere e progetti',
};

/// Le sezioni della barra laterale, nello stesso ordine dell'app Android.
enum Dest {
  chat('Chat', Icons.chat_bubble_outline_rounded, Group.top),
  nutrition('Nutrizionista', Icons.restaurant_rounded, Group.health),
  training('Personal Trainer', Icons.fitness_center_rounded, Group.health),
  reports('Resoconti', Icons.insights_rounded, Group.health),
  shopping('Spesa e dispensa', Icons.shopping_cart_outlined, Group.home),
  recipes('Ricette', Icons.menu_book_outlined, Group.home),
  concierge('Concierge', Icons.room_service_outlined, Group.home),
  trips('Viaggi', Icons.luggage_outlined, Group.home),
  documents('Documenti', Icons.badge_outlined, Group.home),
  study('Studio', Icons.school_outlined, Group.knowledge),
  projects('Officina', Icons.build_outlined, Group.knowledge),
  research('Ricerche', Icons.travel_explore_rounded, Group.knowledge),
  settings('Impostazioni', Icons.settings_outlined, Group.bottom);

  const Dest(this.label, this.icon, this.group);
  final String label;
  final IconData icon;
  final Group group;
}

class Shell extends StatefulWidget {
  const Shell({super.key, required this.st});
  final AlfredState st;

  @override
  State<Shell> createState() => _ShellState();
}

class _ShellState extends State<Shell> {
  late Dest _dest = widget.st.settings.configured ? Dest.chat : Dest.settings;
  late final Set<Dest> _visited = {_dest};
  final List<StreamSubscription<dynamic>> _subs = [];

  AlfredState get st => widget.st;

  @override
  void initState() {
    super.initState();
    _subs.add(
      st.errors.listen((msg) {
        if (!mounted) return;
        ScaffoldMessenger.of(context)
          ..hideCurrentSnackBar()
          ..showSnackBar(
            SnackBar(
              content: Text(msg),
              behavior: SnackBarBehavior.floating,
              width: 520,
            ),
          );
      }),
    );
    _subs.add(st.notices.listen(_notify));
    _subs.add(st.googleAuthUrls.listen(openLink));
  }

  @override
  void dispose() {
    for (final s in _subs) {
      s.cancel();
    }
    super.dispose();
  }

  /// Notifica di Windows solo se la finestra non è in primo piano (e se l'utente le vuole).
  Future<void> _notify(Notice n) async {
    if (!st.settings.notifications) return;
    if (await windowManager.isFocused()) return;
    var body = n.body
        .replaceAll(RegExp(r'[*_`#>]'), '')
        .replaceAll(RegExp(r'\s+'), ' ')
        .trim();
    if (body.length > 220) body = '${body.substring(0, 220)}…';
    final note = LocalNotification(title: n.title, body: body);
    note.onClick = () async {
      await windowManager.show();
      await windowManager.focus();
    };
    await note.show();
  }

  void _go(Dest d) => setState(() {
    _dest = d;
    _visited.add(d);
  });

  void _openResearch(int id) {
    _go(Dest.research);
    st.showResearch(id);
  }

  Widget _screen(Dest d) {
    if (!_visited.contains(d)) return const SizedBox.shrink();
    return switch (d) {
      Dest.chat => ChatScreen(st: st, openResearch: _openResearch),
      Dest.nutrition => PlanScreen(st: st, domain: Domain.nutrition),
      Dest.training => PlanScreen(st: st, domain: Domain.training),
      Dest.reports => ReportsScreen(st: st),
      Dest.shopping => ShoppingScreen(st: st),
      Dest.recipes => RecipesScreen(st: st),
      Dest.concierge => ConciergeScreen(st: st),
      Dest.trips => TripsScreen(st: st),
      Dest.documents => DocumentsScreen(st: st),
      Dest.study => StudyScreen(st: st, openChat: () => _go(Dest.chat)),
      Dest.projects => ProjectsScreen(st: st),
      Dest.research => ResearchScreen(st: st),
      Dest.settings => SettingsScreen(st: st),
    };
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Row(
        children: [
          ListenableBuilder(
            listenable: st,
            builder: (context, _) => _sidebar(),
          ),
          const VerticalDivider(width: 1),
          Expanded(
            child: Stack(
              children: [
                IndexedStack(
                  index: Dest.values.indexOf(_dest),
                  children: [for (final d in Dest.values) _screen(d)],
                ),
                Positioned(
                  right: 20,
                  bottom: 20,
                  child: ListenableBuilder(
                    listenable: st,
                    builder: (context, _) => ConsentPanel(st: st),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  /// Puntino sulla voce: programma da confermare, ricerca in corso, schede da ripassare…
  String? _badge(Dest d) {
    switch (d) {
      case Dest.nutrition:
        return st.proposals.containsKey(Domain.nutrition) ? 'nuovo' : null;
      case Dest.training:
        return st.proposals.containsKey(Domain.training) ? 'nuovo' : null;
      case Dest.research:
        final n =
            st.researches
                ?.where(
                  (r) => r['status'] == 'running' || r['status'] == 'queued',
                )
                .length ??
            0;
        return n > 0 ? '$n' : null;
      case Dest.study:
        final due = (st.study?['due'] as List?)?.length ?? 0;
        return due > 0 ? '$due' : null;
      case Dest.documents:
        final docs = (st.documents?['documents'] as List?) ?? const [];
        final n = docs
            .whereType<Map>()
            .where((x) => x['status'] == 'soon' || x['status'] == 'expired')
            .length;
        return n > 0 ? '$n' : null;
      default:
        return null;
    }
  }

  Widget _sidebar() {
    final scheme = Theme.of(context).colorScheme;
    final (dot, label) = switch (st.conn) {
      Conn.connected => (AlfredColors.online, 'Connesso'),
      Conn.connecting => (AlfredColors.warning, 'Connessione…'),
      Conn.disconnected => (AlfredColors.danger, 'Non connesso'),
    };
    final groups = <Group, List<Dest>>{};
    for (final d in Dest.values.where((d) => d.group != Group.bottom)) {
      groups.putIfAbsent(d.group, () => []).add(d);
    }
    return Container(
      width: 236,
      color: scheme.surface,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Container(
            padding: const EdgeInsets.fromLTRB(18, 20, 18, 16),
            decoration: const BoxDecoration(
              gradient: LinearGradient(
                colors: [AlfredColors.orange, AlfredColors.orangeDark],
              ),
            ),
            child: Row(
              children: [
                const CircleAvatar(
                  radius: 19,
                  backgroundColor: Colors.white,
                  child: Text(
                    'A',
                    style: TextStyle(
                      color: AlfredColors.orange,
                      fontWeight: FontWeight.w800,
                      fontSize: 18,
                    ),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text(
                        'Alfred',
                        style: TextStyle(
                          color: Colors.white,
                          fontWeight: FontWeight.w700,
                          fontSize: 17,
                        ),
                      ),
                      Row(
                        children: [
                          Container(
                            width: 7,
                            height: 7,
                            decoration: BoxDecoration(
                              color: dot,
                              shape: BoxShape.circle,
                              border: Border.all(color: Colors.white, width: 1),
                            ),
                          ),
                          const SizedBox(width: 5),
                          Flexible(
                            child: Text(
                              label,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                color: Colors.white.withValues(alpha: 0.92),
                                fontSize: 12,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          Expanded(
            child: ListView(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
              children: [
                for (final e in groups.entries) ...[
                  if (_groupTitle[e.key] != null)
                    Padding(
                      padding: const EdgeInsets.fromLTRB(14, 12, 8, 4),
                      child: Text(
                        _groupTitle[e.key]!.toUpperCase(),
                        style: const TextStyle(
                          fontSize: 11,
                          letterSpacing: 0.7,
                          color: AlfredColors.muted,
                        ),
                      ),
                    ),
                  for (final d in e.value) _item(d),
                ],
              ],
            ),
          ),
          const Divider(),
          Padding(
            padding: const EdgeInsets.all(10),
            child: _item(Dest.settings),
          ),
        ],
      ),
    );
  }

  Widget _item(Dest d) {
    final selected = d == _dest;
    final badge = _badge(d);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 1),
      child: Material(
        color: selected
            ? AlfredColors.orange.withValues(alpha: 0.12)
            : Colors.transparent,
        borderRadius: BorderRadius.circular(10),
        child: InkWell(
          borderRadius: BorderRadius.circular(10),
          onTap: () => _go(d),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
            child: Row(
              children: [
                Icon(
                  d.icon,
                  size: 20,
                  color: selected ? AlfredColors.orange : AlfredColors.muted,
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    d.label,
                    style: TextStyle(
                      fontWeight: selected
                          ? FontWeight.w600
                          : FontWeight.normal,
                      color: selected ? AlfredColors.orangeDark : null,
                    ),
                  ),
                ),
                if (badge != null) Pill(badge),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

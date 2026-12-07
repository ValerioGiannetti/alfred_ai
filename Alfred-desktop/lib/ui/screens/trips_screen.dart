import 'package:flutter/material.dart';

import '../../core/util.dart';
import '../../state/alfred_state.dart';
import '../theme.dart';
import '../widgets/common.dart';

IconData _kindIcon(String k) => switch (k) {
  'trasporto' => Icons.flight_takeoff_rounded,
  'alloggio' => Icons.hotel_rounded,
  'cibo' => Icons.restaurant_rounded,
  'attività' => Icons.local_activity_outlined,
  _ => Icons.push_pin_outlined,
};

/// Viaggi della famiglia: programma giorno per giorno e lista delle cose da preparare.
class TripsScreen extends StatefulWidget {
  const TripsScreen({super.key, required this.st});
  final AlfredState st;

  @override
  State<TripsScreen> createState() => _TripsScreenState();
}

class _TripsScreenState extends State<TripsScreen> {
  int? _selected;

  AlfredState get st => widget.st;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: st,
      builder: (context, _) {
        final trips = st.trips;
        final sel =
            trips?.where((t) => t.iN('id') == _selected).firstOrNull ??
            trips?.firstOrNull;
        return AppPage(
          title: 'Viaggi',
          subtitle: 'Programma, prenotazioni e cose da mettere in valigia, condivisi con la famiglia',
          child: trips == null
              ? const EmptyState(
                  icon: Icons.luggage_outlined,
                  text: 'Carico i viaggi…',
                )
              : trips.isEmpty
              ? const EmptyState(
                  icon: Icons.luggage_outlined,
                  text:
                      'Nessun viaggio in programma. Chiedilo ad Alfred: "organizza un weekend a Firenze '
                      'per due, a marzo, in treno".',
                )
              : Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    SizedBox(
                      width: 280,
                      child: ListView(
                        padding: const EdgeInsets.all(16),
                        children: [
                          for (final t in trips)
                            ListTile(
                              selected: identical(t, sel),
                              shape: RoundedRectangleBorder(
                                borderRadius: BorderRadius.circular(10),
                              ),
                              leading: const Icon(Icons.luggage_outlined),
                              title: Text(t.s('title')),
                              subtitle: Text(
                                '${isoDay(t.s('start_date'))} → ${isoDay(t.s('end_date'))}',
                              ),
                              onTap: () =>
                                  setState(() => _selected = t.i('id')),
                            ),
                        ],
                      ),
                    ),
                    const VerticalDivider(width: 1),
                    Expanded(
                      child: sel == null
                          ? const SizedBox.shrink()
                          : _detail(sel),
                    ),
                  ],
                ),
        );
      },
    );
  }

  Widget _detail(Json t) {
    final byDay = <String, List<Json>>{};
    for (final it in t.objs('items')) {
      byDay.putIfAbsent(it.s('day'), () => []).add(it);
    }
    final days = byDay.keys.toList()..sort();
    final checks = <String, List<Json>>{};
    for (final c in t.objs('checklist')) {
      checks.putIfAbsent(c.s('category', 'Bagaglio'), () => []).add(c);
    }
    final tripId = t.i('id');
    return ListView(
      padding: const EdgeInsets.all(24),
      children: [
        Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    t.s('title'),
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                  Text(
                    [
                      t.s('destination'),
                      '${isoDay(t.s('start_date'))} → ${isoDay(t.s('end_date'))}',
                      if (t.i('nights') > 0) '${t.i('nights')} notti',
                      if (t.strs('travelers').isNotEmpty)
                        t.strs('travelers').join(', '),
                    ].join(' · '),
                    style: const TextStyle(color: AlfredColors.muted),
                  ),
                ],
              ),
            ),
            TextButton.icon(
              icon: const Icon(
                Icons.cancel_outlined,
                color: AlfredColors.danger,
                size: 18,
              ),
              label: const Text(
                'Annulla viaggio',
                style: TextStyle(color: AlfredColors.danger),
              ),
              onPressed: () async {
                if (await confirm(
                  context,
                  'Annullare il viaggio?',
                  'Sparisce per tutta la famiglia.',
                  ok: 'Annulla viaggio',
                )) {
                  st.tripUpdate({'op': 'cancel_trip', 'tripId': tripId});
                }
              },
            ),
          ],
        ),
        const SizedBox(height: 8),
        Wrap(
          spacing: 6,
          runSpacing: 4,
          children: [
            if (t.sn('transport') != null)
              Pill(t.s('transport'), icon: Icons.train_outlined),
            if (t.sn('lodging') != null)
              Pill(t.s('lodging'), icon: Icons.hotel_outlined),
            if (t.b('abroad')) const Pill('Estero', icon: Icons.public_rounded),
            ...t.strs('style').map((s) => Pill(s, color: AlfredColors.muted)),
          ],
        ),
        for (final w in t.strs('docWarnings'))
          Container(
            margin: const EdgeInsets.only(top: 10),
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(
              color: AlfredColors.danger.withValues(alpha: 0.1),
              borderRadius: BorderRadius.circular(10),
            ),
            child: Row(
              children: [
                const Icon(
                  Icons.warning_amber_rounded,
                  color: AlfredColors.danger,
                ),
                const SizedBox(width: 8),
                Expanded(child: Text(w)),
              ],
            ),
          ),
        if (t.sn('notes') != null)
          Padding(
            padding: const EdgeInsets.only(top: 10),
            child: Text(t.s('notes')),
          ),
        const SizedBox(height: 16),
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              flex: 3,
              child: Panel(
                title: 'Programma',
                child: days.isEmpty
                    ? const Text(
                        'Ancora nessuna tappa.',
                        style: TextStyle(color: AlfredColors.muted),
                      )
                    : Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          for (final d in days) ...[
                            Padding(
                              padding: const EdgeInsets.only(top: 8, bottom: 4),
                              child: Text(
                                capitalize(isoDay(d)),
                                style: const TextStyle(
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            ),
                            for (final it
                                in (byDay[d]!..sort(
                                  (a, b) => a.s('time').compareTo(b.s('time')),
                                )))
                              ListTile(
                                dense: true,
                                contentPadding: EdgeInsets.zero,
                                leading: Icon(
                                  _kindIcon(it.s('kind')),
                                  color: AlfredColors.orange,
                                ),
                                title: Text(
                                  '${it.sn('time') != null ? '${it.s('time')}  ' : ''}${it.s('title')}',
                                ),
                                subtitle: Text(
                                  [
                                    if (it.sn('place') != null) it.s('place'),
                                    if (it.sn('booking_ref') != null)
                                      'prenotazione ${it.s('booking_ref')}',
                                    if (it.sn('notes') != null) it.s('notes'),
                                  ].join(' · '),
                                ),
                                trailing: Row(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    if (it.sn('link') != null)
                                      IconButton(
                                        tooltip: 'Apri il link',
                                        icon: const Icon(
                                          Icons.open_in_new_rounded,
                                          size: 18,
                                        ),
                                        onPressed: () => openLink(it.s('link')),
                                      ),
                                    IconButton(
                                      tooltip: 'Togli',
                                      icon: const Icon(
                                        Icons.close_rounded,
                                        size: 18,
                                      ),
                                      onPressed: () => st.tripUpdate({
                                        'op': 'remove_item',
                                        'tripId': tripId,
                                        'id': it.i('id'),
                                      }),
                                    ),
                                  ],
                                ),
                              ),
                          ],
                        ],
                      ),
              ),
            ),
            const SizedBox(width: 16),
            Expanded(
              flex: 2,
              child: Panel(
                title: 'Da preparare',
                trailing: IconButton(
                  tooltip: 'Aggiungi',
                  icon: const Icon(Icons.add_rounded),
                  onPressed: () async {
                    final text = await askText(
                      context,
                      'Cosa aggiungo?',
                      hint: 'es. caricabatterie, ombrello',
                      ok: 'Aggiungi',
                    );
                    if (text != null && text.trim().isNotEmpty) {
                      st.tripUpdate({
                        'op': 'add_check',
                        'tripId': tripId,
                        'text': text.trim(),
                      });
                    }
                  },
                ),
                child: checks.isEmpty
                    ? const Text(
                        'Lista vuota.',
                        style: TextStyle(color: AlfredColors.muted),
                      )
                    : Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          for (final e in checks.entries) ...[
                            Padding(
                              padding: const EdgeInsets.only(top: 8),
                              child: Text(
                                e.key.toUpperCase(),
                                style: const TextStyle(
                                  fontSize: 12,
                                  color: AlfredColors.muted,
                                  letterSpacing: 0.6,
                                ),
                              ),
                            ),
                            for (final c in e.value)
                              CheckboxListTile(
                                dense: true,
                                contentPadding: EdgeInsets.zero,
                                controlAffinity:
                                    ListTileControlAffinity.leading,
                                value: c.b('checked'),
                                title: Text(c.s('text')),
                                onChanged: (v) => st.tripUpdate({
                                  'op': v == true ? 'check' : 'uncheck',
                                  'tripId': tripId,
                                  'id': c.i('id'),
                                }),
                                secondary: IconButton(
                                  icon: const Icon(
                                    Icons.close_rounded,
                                    size: 16,
                                  ),
                                  onPressed: () => st.tripUpdate({
                                    'op': 'remove_check',
                                    'tripId': tripId,
                                    'id': c.i('id'),
                                  }),
                                ),
                              ),
                          ],
                        ],
                      ),
              ),
            ),
          ],
        ),
      ],
    );
  }
}

import 'package:flutter/material.dart';

import '../../core/util.dart';
import '../../net/protocol.dart';
import '../../state/alfred_state.dart';
import '../theme.dart';
import '../widgets/common.dart';

const _types = {
  null: 'Tutto',
  'restaurant': 'Ristoranti',
  'hotel': 'Hotel',
  'event': 'Eventi',
  'experience': 'Esperienze',
};

/// Concierge: ristoranti, hotel, eventi ed esperienze; le prenotazioni passano sempre dalla conferma.
class ConciergeScreen extends StatefulWidget {
  const ConciergeScreen({super.key, required this.st});
  final AlfredState st;

  @override
  State<ConciergeScreen> createState() => _ConciergeScreenState();
}

class _ConciergeScreenState extends State<ConciergeScreen> {
  late final _city = TextEditingController(
    text: widget.st.settings.conciergeCity,
  );
  final _query = TextEditingController();
  String? _type;

  AlfredState get st => widget.st;

  @override
  void dispose() {
    _city.dispose();
    _query.dispose();
    super.dispose();
  }

  void _search() {
    final city = _city.text.trim();
    if (city != st.settings.conciergeCity) st.settings.setConciergeCity(city);
    st.requestConcierge(
      type: _type,
      city: city.isEmpty ? null : city,
      query: _query.text,
    );
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: st,
      builder: (context, _) {
        final loading = st.loading.contains(Domain.concierge);
        return AppPage(
          title: 'Concierge',
          subtitle: st.conciergeCity != null
              ? 'Proposte a ${st.conciergeCity}'
              : 'Ristoranti, hotel, eventi ed esperienze',
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(24, 16, 24, 8),
                child: Row(
                  children: [
                    SizedBox(
                      width: 200,
                      child: TextField(
                        controller: _city,
                        decoration: const InputDecoration(
                          labelText: 'Città',
                          prefixIcon: Icon(Icons.place_outlined),
                        ),
                        onSubmitted: (_) => _search(),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: TextField(
                        controller: _query,
                        decoration: const InputDecoration(
                          labelText: 'Cosa cerchi? (sushi, spa, jazz, pizzeria per bambini…)',
                          prefixIcon: Icon(Icons.search_rounded),
                        ),
                        onSubmitted: (_) => _search(),
                      ),
                    ),
                    const SizedBox(width: 10),
                    FilledButton(
                      onPressed: loading ? null : _search,
                      child: const Text('Cerca'),
                    ),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 24),
                child: Wrap(
                  spacing: 6,
                  children: [
                    for (final e in _types.entries)
                      ChoiceChip(
                        label: Text(e.value),
                        selected: _type == e.key,
                        onSelected: (_) {
                          setState(() => _type = e.key);
                          _search();
                        },
                      ),
                  ],
                ),
              ),
              const SizedBox(height: 8),
              if (loading) const LinearProgressIndicator(minHeight: 2),
              Expanded(
                child: st.cards.isEmpty
                    ? EmptyState(
                        icon: Icons.room_service_outlined,
                        text: loading
                            ? 'Cerco…'
                            : 'Nessuna proposta. Scegli una città e cerca.',
                      )
                    : SingleChildScrollView(
                        padding: const EdgeInsets.all(24),
                        child: Wrap(
                          spacing: 16,
                          runSpacing: 16,
                          children: [
                            for (final c in st.cards) _CardTile(c: c, st: st),
                          ],
                        ),
                      ),
              ),
            ],
          ),
        );
      },
    );
  }
}

class _CardTile extends StatelessWidget {
  const _CardTile({required this.c, required this.st});
  final Json c;
  final AlfredState st;

  @override
  Widget build(BuildContext context) {
    final img = c.sn('imageUrl');
    final starts = c.iN('startsAt');
    return SizedBox(
      width: 320,
      child: Card(
        clipBehavior: Clip.antiAlias,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            SizedBox(
              height: 150,
              child: img == null
                  ? Container(
                      color: AlfredColors.orangeSoft,
                      child: const Icon(
                        Icons.image_outlined,
                        size: 40,
                        color: AlfredColors.orange,
                      ),
                    )
                  : Image.network(
                      img,
                      fit: BoxFit.cover,
                      errorBuilder: (_, __, ___) =>
                          Container(color: AlfredColors.orangeSoft),
                    ),
            ),
            Padding(
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          c.s('title'),
                          style: const TextStyle(
                            fontWeight: FontWeight.w700,
                            fontSize: 15.5,
                          ),
                        ),
                      ),
                      if (c.dN('rating') != null) ...[
                        const Icon(
                          Icons.star_rounded,
                          size: 16,
                          color: AlfredColors.warning,
                        ),
                        Text(c.dN('rating')!.toStringAsFixed(1)),
                      ],
                    ],
                  ),
                  if (c.sn('subtitle') != null)
                    Text(
                      c.s('subtitle'),
                      style: const TextStyle(color: AlfredColors.muted),
                    ),
                  const SizedBox(height: 6),
                  Wrap(
                    spacing: 6,
                    runSpacing: 4,
                    children: [
                      if (c.sn('category') != null) Pill(c.s('category')),
                      if (c.sn('cuisine') != null)
                        Pill(c.s('cuisine'), color: AlfredColors.muted),
                      if (c.sn('price') != null)
                        Pill(c.s('price'), color: AlfredColors.online),
                      if (starts != null)
                        Pill(
                          '${dateMs(starts)} ${hhmm(starts)}',
                          color: AlfredColors.muted,
                        ),
                    ],
                  ),
                  if (c.sn('description') != null)
                    Padding(
                      padding: const EdgeInsets.only(top: 8),
                      child: Text(
                        c.s('description'),
                        maxLines: 4,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(height: 1.35),
                      ),
                    ),
                  if (c.sn('address') != null || c.sn('venue') != null)
                    Padding(
                      padding: const EdgeInsets.only(top: 6),
                      child: Text(
                        c.sn('venue') ?? c.s('address'),
                        style: const TextStyle(
                          fontSize: 12.5,
                          color: AlfredColors.muted,
                        ),
                      ),
                    ),
                  if (c.sn('phone') != null)
                    Text(
                      c.s('phone'),
                      style: const TextStyle(
                        fontSize: 12.5,
                        color: AlfredColors.muted,
                      ),
                    ),
                  const SizedBox(height: 10),
                  Row(
                    children: [
                      if (c.sn('actionUrl') != null)
                        TextButton(
                          onPressed: () => openLink(c.s('actionUrl')),
                          child: Text(c.s('actionLabel', 'Apri')),
                        ),
                      const Spacer(),
                      if (c.b('bookable'))
                        FilledButton(
                          onPressed: () => _book(context),
                          child: const Text('Prenota'),
                        ),
                    ],
                  ),
                  if (c.sn('attribution') != null)
                    Text(
                      c.s('attribution'),
                      style: const TextStyle(
                        fontSize: 10.5,
                        color: AlfredColors.muted,
                      ),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _book(BuildContext context) async {
    final hotel = c.s('type') == 'hotel';
    DateTime date = DateTime.now().add(const Duration(days: 1));
    DateTime checkOut = date.add(const Duration(days: 1));
    TimeOfDay time = const TimeOfDay(hour: 20, minute: 0);
    int people = 2;
    final notes = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, set) => AlertDialog(
          title: Text('Prenota: ${c.s('title')}'),
          content: SizedBox(
            width: 420,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.event_outlined),
                  title: Text(
                    hotel
                        ? 'Arrivo: ${isoDay(isoDate(date))}'
                        : 'Giorno: ${isoDay(isoDate(date))}',
                  ),
                  onTap: () async {
                    final d = await showDatePicker(
                      context: ctx,
                      initialDate: date,
                      firstDate: DateTime.now(),
                      lastDate: DateTime.now().add(const Duration(days: 365)),
                    );
                    if (d != null) {
                      set(() {
                        date = d;
                        if (!checkOut.isAfter(date))
                          checkOut = date.add(const Duration(days: 1));
                      });
                    }
                  },
                ),
                if (hotel)
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    leading: const Icon(Icons.event_busy_outlined),
                    title: Text('Partenza: ${isoDay(isoDate(checkOut))}'),
                    onTap: () async {
                      final d = await showDatePicker(
                        context: ctx,
                        initialDate: checkOut,
                        firstDate: date.add(const Duration(days: 1)),
                        lastDate: date.add(const Duration(days: 60)),
                      );
                      if (d != null) set(() => checkOut = d);
                    },
                  )
                else
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    leading: const Icon(Icons.schedule_outlined),
                    title: Text('Ora: ${two(time.hour)}:${two(time.minute)}'),
                    onTap: () async {
                      final t = await showTimePicker(
                        context: ctx,
                        initialTime: time,
                      );
                      if (t != null) set(() => time = t);
                    },
                  ),
                Row(
                  children: [
                    const Icon(Icons.group_outlined),
                    const SizedBox(width: 16),
                    Text('Persone: $people'),
                    const Spacer(),
                    IconButton(
                      onPressed: people > 1 ? () => set(() => people--) : null,
                      icon: const Icon(Icons.remove),
                    ),
                    IconButton(
                      onPressed: people < 20 ? () => set(() => people++) : null,
                      icon: const Icon(Icons.add),
                    ),
                  ],
                ),
                TextField(
                  controller: notes,
                  decoration: const InputDecoration(
                    labelText: 'Note (facoltative)',
                  ),
                ),
                const SizedBox(height: 10),
                const Text(
                  'Prima ti mostro la proposta: non prenoto niente senza la tua conferma.',
                  style: TextStyle(fontSize: 12, color: AlfredColors.muted),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('Annulla'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Continua'),
            ),
          ],
        ),
      ),
    );
    if (ok == true) {
      st.requestBooking(c, {
        'cardId': c.s('id'),
        'date': hotel ? null : isoDate(date),
        'time': hotel ? null : '${two(time.hour)}:${two(time.minute)}',
        'partySize': people,
        'checkIn': hotel ? isoDate(date) : null,
        'checkOut': hotel ? isoDate(checkOut) : null,
        'notes': notes.text.trim().isEmpty ? null : notes.text.trim(),
      });
    }
    notes.dispose();
  }
}

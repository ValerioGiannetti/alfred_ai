import 'package:flutter/material.dart';

import '../../core/util.dart';
import '../../state/alfred_state.dart';
import '../theme.dart';
import '../widgets/common.dart';

String _kindIcon(String k) => switch (k) {
  'passaporto' => '🛂',
  'carta d\'identità' => '🪪',
  'patente' => '🚗',
  'tessera sanitaria' => '🏥',
  _ => '📄',
};

/// Documenti personali con le scadenze. Restano tra app e server: non arrivano mai ai modelli.
class DocumentsScreen extends StatelessWidget {
  const DocumentsScreen({super.key, required this.st});
  final AlfredState st;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: st,
      builder: (context, _) {
        final data = st.documents;
        final docs = data?.objs('documents') ?? <Json>[];
        final kinds = (data?.strs('kinds') ?? <String>[]).isEmpty
            ? [
                'passaporto',
                'carta d\'identità',
                'patente',
                'tessera sanitaria',
                'altro',
              ]
            : data!.strs('kinds');
        return AppPage(
          title: 'Documenti',
          subtitle: 'Scadenze di passaporti, carte d\'identità, patenti… Non passano mai dai modelli di IA',
          actions: [
            FilledButton.icon(
              icon: const Icon(Icons.add_rounded, size: 18),
              label: const Text('Aggiungi'),
              onPressed: () => _edit(context, kinds, null),
            ),
          ],
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (data != null && !data.b('secretsEnabled', true))
                Container(
                  margin: const EdgeInsets.fromLTRB(24, 16, 24, 0),
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: AlfredColors.warning.withValues(alpha: 0.12),
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: const Text(
                    'Sul server manca ALFRED_SECRET_KEY: numeri e note dei documenti non vengono salvati.',
                  ),
                ),
              Expanded(
                child: data == null
                    ? const EmptyState(
                        icon: Icons.badge_outlined,
                        text: 'Carico i documenti…',
                      )
                    : docs.isEmpty
                    ? const EmptyState(
                        icon: Icons.badge_outlined,
                        text:
                            'Nessun documento. Aggiungili per ricevere '
                            'un avviso prima della scadenza (anche quando prepari un viaggio).',
                      )
                    : ListView(
                        padding: const EdgeInsets.all(24),
                        children: [
                          for (final d in docs)
                            Padding(
                              padding: const EdgeInsets.only(bottom: 10),
                              child: Card(
                                child: ListTile(
                                  leading: Text(
                                    _kindIcon(d.s('kind')),
                                    style: const TextStyle(fontSize: 26),
                                  ),
                                  title: Text(
                                    '${capitalize(d.s('kind'))} · ${d.s('holder')}',
                                  ),
                                  subtitle: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Text(
                                        [
                                          if (d.sn('expires') != null)
                                            'scade ${isoDay(d.s('expires'))}',
                                          if (d.iN('daysLeft') != null)
                                            _left(d.i('daysLeft')),
                                          if (!d.b('mine', true))
                                            'di ${d.s('owner')}',
                                          if (d.b('shared'))
                                            'condiviso con la famiglia',
                                        ].join(' · '),
                                      ),
                                      if (d.s('advice').isNotEmpty)
                                        Text(
                                          d.s('advice'),
                                          style: TextStyle(
                                            color: _color(d.s('status')),
                                          ),
                                        ),
                                    ],
                                  ),
                                  trailing: Row(
                                    mainAxisSize: MainAxisSize.min,
                                    children: [
                                      _statusPill(d.s('status')),
                                      if (d.b('mine', true)) ...[
                                        IconButton(
                                          tooltip: 'Modifica',
                                          icon: const Icon(
                                            Icons.edit_outlined,
                                            size: 18,
                                          ),
                                          onPressed: () =>
                                              _edit(context, kinds, d),
                                        ),
                                        IconButton(
                                          tooltip: 'Elimina',
                                          icon: const Icon(
                                            Icons.delete_outline_rounded,
                                            size: 18,
                                          ),
                                          onPressed: () async {
                                            if (await confirm(
                                              context,
                                              'Eliminare il documento?',
                                              '${capitalize(d.s('kind'))} di ${d.s('holder')}',
                                            )) {
                                              st.deleteDocument(d.i('id'));
                                            }
                                          },
                                        ),
                                      ],
                                    ],
                                  ),
                                ),
                              ),
                            ),
                        ],
                      ),
              ),
            ],
          ),
        );
      },
    );
  }

  static String _left(int n) => n < 0
      ? 'scaduto da ${-n} giorni'
      : n == 0
      ? 'scade oggi'
      : 'tra $n giorni';

  static Color _color(String status) => switch (status) {
    'expired' => AlfredColors.danger,
    'soon' => AlfredColors.warning,
    'ok' => AlfredColors.online,
    _ => AlfredColors.muted,
  };

  static Widget _statusPill(String status) => switch (status) {
    'expired' => const Pill('Scaduto', color: AlfredColors.danger),
    'soon' => const Pill('In scadenza', color: AlfredColors.warning),
    'ok' => const Pill('Valido', color: AlfredColors.online),
    _ => const SizedBox.shrink(),
  };

  Future<void> _edit(BuildContext context, List<String> kinds, Json? d) async {
    String kind = d?.s('kind') ?? kinds.first;
    final holder = TextEditingController(text: d?.s('holder') ?? '');
    final number = TextEditingController(text: d?.s('number') ?? '');
    final notes = TextEditingController(text: d?.s('notes') ?? '');
    final lead = TextEditingController(text: '${d?.i('leadDays', 30) ?? 30}');
    DateTime? issued = parseDay(d?.sn('issued'));
    DateTime? expires = parseDay(d?.sn('expires'));
    bool shared = d?.b('shared') ?? false;
    Future<DateTime?> pick(BuildContext c, DateTime? initial) => showDatePicker(
      context: c,
      initialDate: initial ?? DateTime.now(),
      firstDate: DateTime(1950),
      lastDate: DateTime(2100),
    );
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, set) => AlertDialog(
          title: Text(d == null ? 'Nuovo documento' : 'Modifica documento'),
          content: SizedBox(
            width: 460,
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Wrap(
                    spacing: 6,
                    runSpacing: 4,
                    children: [
                      for (final k in kinds)
                        ChoiceChip(
                          label: Text(capitalize(k)),
                          selected: kind == k,
                          onSelected: (_) => set(() => kind = k),
                        ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  TextField(
                    controller: holder,
                    decoration: const InputDecoration(
                      labelText: 'Intestatario',
                    ),
                  ),
                  const SizedBox(height: 10),
                  TextField(
                    controller: number,
                    decoration: const InputDecoration(
                      labelText: 'Numero (cifrato sul server)',
                    ),
                  ),
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    title: Text(
                      issued == null
                          ? 'Rilascio: —'
                          : 'Rilascio: ${isoDay(isoDate(issued!))}',
                    ),
                    trailing: const Icon(Icons.event_outlined),
                    onTap: () async {
                      final x = await pick(c, issued);
                      if (x != null) set(() => issued = x);
                    },
                  ),
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    title: Text(
                      expires == null
                          ? 'Scadenza: —'
                          : 'Scadenza: ${isoDay(isoDate(expires!))}',
                    ),
                    trailing: const Icon(Icons.event_busy_outlined),
                    onTap: () async {
                      final x = await pick(c, expires);
                      if (x != null) set(() => expires = x);
                    },
                  ),
                  TextField(
                    controller: lead,
                    decoration: const InputDecoration(
                      labelText: 'Avvisami giorni prima',
                    ),
                  ),
                  const SizedBox(height: 10),
                  TextField(
                    controller: notes,
                    maxLines: 2,
                    decoration: const InputDecoration(labelText: 'Note'),
                  ),
                  SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('Condividi la scadenza con la famiglia'),
                    value: shared,
                    onChanged: (v) => set(() => shared = v),
                  ),
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(c, false),
              child: const Text('Annulla'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(c, true),
              child: const Text('Salva'),
            ),
          ],
        ),
      ),
    );
    if (ok == true && holder.text.trim().isNotEmpty) {
      st.saveDocument({
        'id': d?.iN('id'),
        'kind': kind,
        'holder': holder.text.trim(),
        'number': number.text.trim().isEmpty ? null : number.text.trim(),
        'notes': notes.text.trim().isEmpty ? null : notes.text.trim(),
        'issued': issued == null ? null : isoDate(issued!),
        'expires': expires == null ? null : isoDate(expires!),
        'shared': shared,
        'leadDays': int.tryParse(lead.text.trim()) ?? 30,
      });
    }
    holder.dispose();
    number.dispose();
    notes.dispose();
    lead.dispose();
  }
}

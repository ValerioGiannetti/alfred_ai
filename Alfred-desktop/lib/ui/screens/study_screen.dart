import 'package:flutter/material.dart';

import '../../core/util.dart';
import '../../state/alfred_state.dart';
import '../theme.dart';
import '../widgets/common.dart';

/// Studio con il tutor: percorsi, argomenti e ripasso con le schede (ripetizione dilazionata).
class StudyScreen extends StatefulWidget {
  const StudyScreen({super.key, required this.st, this.openChat});
  final AlfredState st;

  /// Porta alla chat (per "Riprendi da qui": il Tutor spiega l'argomento).
  final VoidCallback? openChat;

  @override
  State<StudyScreen> createState() => _StudyScreenState();
}

class _StudyScreenState extends State<StudyScreen> {
  bool _reviewing = false;
  int _card = 0;
  bool _shown = false;
  List<Json> _session = [];

  AlfredState get st => widget.st;

  void _startReview(List<Json> due) {
    setState(() {
      _session = List.of(due);
      _card = 0;
      _shown = false;
      _reviewing = true;
    });
  }

  void _answer(bool correct) {
    final c = _session[_card];
    final last = _card == _session.length - 1;
    st.studyUpdate({
      'op': 'review',
      'cardId': c.i('id'),
      'correct': correct,
      'finished': last,
    });
    setState(() {
      if (last) {
        _reviewing = false;
      } else {
        _card++;
        _shown = false;
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: st,
      builder: (context, _) {
        final data = st.study;
        final due = data?.objs('due') ?? <Json>[];
        final paths = data?.objs('paths') ?? <Json>[];
        return AppPage(
          title: 'Studio',
          subtitle: 'Percorsi con il tutor e ripasso con le schede',
          actions: [
            if (due.isNotEmpty && !_reviewing)
              FilledButton.icon(
                icon: const Icon(Icons.style_outlined, size: 18),
                label: Text('Ripassa ${due.length} schede'),
                onPressed: () => _startReview(due),
              ),
          ],
          child: data == null
              ? const EmptyState(
                  icon: Icons.school_outlined,
                  text: 'Carico i percorsi…',
                )
              : _reviewing
              ? _review()
              : paths.isEmpty
              ? const EmptyState(
                  icon: Icons.school_outlined,
                  text:
                      'Nessun percorso. Chiedi al tutor: "voglio imparare l\'inglese per lavoro, '
                      '20 minuti al giorno" e ti prepara argomenti e schede.',
                )
              : ListView(
                  padding: const EdgeInsets.all(24),
                  children: [
                    for (final p in paths)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 16),
                        child: _path(p),
                      ),
                  ],
                ),
        );
      },
    );
  }

  Widget _review() {
    final c = _session[_card];
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 620),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Scheda ${_card + 1} di ${_session.length}${c.sn('subject') != null ? ' · ${c.s('subject')}' : ''}',
              textAlign: TextAlign.center,
              style: const TextStyle(color: AlfredColors.muted),
            ),
            const SizedBox(height: 12),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(28),
                child: Column(
                  children: [
                    SelectableText(
                      c.s('front'),
                      textAlign: TextAlign.center,
                      style: const TextStyle(
                        fontSize: 20,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    if (_shown) ...[
                      const Divider(height: 36),
                      SelectableText(
                        c.s('back'),
                        textAlign: TextAlign.center,
                        style: const TextStyle(fontSize: 17, height: 1.4),
                      ),
                    ],
                  ],
                ),
              ),
            ),
            const SizedBox(height: 16),
            if (!_shown)
              FilledButton(
                onPressed: () => setState(() => _shown = true),
                child: const Text('Mostra la risposta'),
              )
            else
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton.icon(
                      icon: const Icon(
                        Icons.close_rounded,
                        color: AlfredColors.danger,
                      ),
                      label: const Text('Non la sapevo'),
                      onPressed: () => _answer(false),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: FilledButton.icon(
                      icon: const Icon(Icons.check_rounded),
                      label: const Text('La sapevo'),
                      onPressed: () => _answer(true),
                    ),
                  ),
                ],
              ),
            TextButton(
              onPressed: () => setState(() => _reviewing = false),
              child: const Text('Interrompi'),
            ),
          ],
        ),
      ),
    );
  }

  /// Riprende il percorso da questo argomento: lo segna "in corso" (i precedenti restano come sono)
  /// e chiede al Tutor di spiegarlo, in chat.
  void _resume(Json p, Json t) {
    final pathId = p.i('id');
    if (t.s('status') != 'doing') {
      st.studyUpdate({'op': 'topic', 'pathId': pathId, 'idx': t.i('idx'), 'status': 'doing'});
    }
    st.sendChat(
      'Riprendiamo il percorso "${p.s('subject')}" dalla tappa ${t.i('idx')}: '
      '"${t.s('title')}". Spiegamela dall\'inizio e alla fine fammi qualche domanda per vedere se ho capito.',
    );
    widget.openChat?.call();
  }

  Widget _path(Json p) {
    final topics = p.objs('topics');
    final done = topics.where((t) => t.s('status') == 'done').length;
    final pathId = p.i('id');
    return Panel(
      title: p.s('subject'),
      trailing: PopupMenuButton<String>(
        onSelected: (v) async {
          if (v == 'archive') {
            st.studyUpdate({'op': 'archive', 'pathId': pathId});
          } else if (v == 'delete' &&
              await confirm(
                context,
                'Eliminare il percorso?',
                'Argomenti e schede si perdono per sempre.',
              )) {
            st.studyUpdate({'op': 'delete', 'pathId': pathId});
          }
        },
        itemBuilder: (_) => const [
          PopupMenuItem(value: 'archive', child: Text('Archivia')),
          PopupMenuItem(value: 'delete', child: Text('Elimina')),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            [
              if (p.sn('goal') != null) p.s('goal'),
              if (p.sn('level') != null) 'livello ${p.s('level')}',
              if (p.iN('minutes_per_day') != null)
                '${p.i('minutes_per_day')} min al giorno',
              if (p.sn('learner') != null) 'per ${p.s('learner')}',
            ].join(' · '),
            style: const TextStyle(color: AlfredColors.muted),
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: ClipRRect(
                  borderRadius: BorderRadius.circular(6),
                  child: LinearProgressIndicator(
                    value: topics.isEmpty ? 0 : done / topics.length,
                    minHeight: 8,
                    backgroundColor: AlfredColors.orange.withValues(
                      alpha: 0.12,
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 10),
              Text('$done/${topics.length} argomenti'),
              const SizedBox(width: 16),
              Text(
                '${p.i('cards_known')}/${p.i('cards')} schede imparate',
                style: const TextStyle(color: AlfredColors.muted),
              ),
              if (p.i('due') > 0) ...[
                const SizedBox(width: 10),
                Pill('${p.i('due')} da ripassare'),
              ],
            ],
          ),
          const SizedBox(height: 12),
          for (final t in topics)
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              leading: Icon(
                switch (t.s('status')) {
                  'done' => Icons.check_circle_rounded,
                  'doing' => Icons.play_circle_rounded,
                  _ => Icons.radio_button_unchecked_rounded,
                },
                color: switch (t.s('status')) {
                  'done' => AlfredColors.online,
                  'doing' => AlfredColors.orange,
                  _ => AlfredColors.muted,
                },
              ),
              title: Text(
                '${t.i('idx')}. ${t.s('title')}',
                style: TextStyle(
                  color: t.s('status') == 'done' ? AlfredColors.muted : null,
                ),
              ),
              subtitle: t.sn('notes') != null ? Text(t.s('notes')) : null,
              // clic sull'argomento: si riparte da qui con il Tutor
              onTap: () => _resume(p, t),
              trailing: PopupMenuButton<String>(
                tooltip: 'Stato',
                onSelected: (v) async {
                  if (v == 'resume') {
                    _resume(p, t);
                  } else if (v == 'delete') {
                    if (await confirm(
                      context,
                      'Togliere l\'argomento?',
                      t.s('title'),
                    )) {
                      st.studyUpdate({
                        'op': 'topic_delete',
                        'pathId': pathId,
                        'idx': t.i('idx'),
                      });
                    }
                  } else {
                    st.studyUpdate({
                      'op': 'topic',
                      'pathId': pathId,
                      'idx': t.i('idx'),
                      'status': v,
                    });
                  }
                },
                itemBuilder: (_) => const [
                  PopupMenuItem(value: 'resume', child: Text('Riprendi da qui')),
                  PopupMenuDivider(),
                  PopupMenuItem(value: 'done', child: Text('Fatto')),
                  PopupMenuItem(value: 'doing', child: Text('In corso')),
                  PopupMenuItem(value: 'todo', child: Text('Da fare')),
                  PopupMenuDivider(),
                  PopupMenuItem(value: 'delete', child: Text('Togli')),
                ],
              ),
            ),
          if (p.objs('card_list').isNotEmpty)
            ExpansionTile(
              tilePadding: EdgeInsets.zero,
              title: Text('Schede (${p.objs('card_list').length})'),
              children: [
                for (final c in p.objs('card_list'))
                  ListTile(
                    dense: true,
                    title: Text(c.s('front')),
                    subtitle: Text(c.s('back')),
                    trailing: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Pill(
                          'scatola ${c.i('box', 1)}',
                          color: AlfredColors.muted,
                        ),
                        IconButton(
                          tooltip: 'Elimina scheda',
                          icon: const Icon(
                            Icons.delete_outline_rounded,
                            size: 18,
                          ),
                          onPressed: () => st.studyUpdate({
                            'op': 'card_delete',
                            'cardId': c.i('id'),
                          }),
                        ),
                      ],
                    ),
                  ),
              ],
            ),
        ],
      ),
    );
  }
}

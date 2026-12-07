import 'package:flutter/material.dart';
import 'package:flutter_svg/flutter_svg.dart';

import '../../core/util.dart';
import '../../state/alfred_state.dart';
import '../theme.dart';
import 'common.dart';
import 'markdown.dart';

// ---------------------------------------------------------------- ricetta
class RecipeView extends StatelessWidget {
  const RecipeView(this.r, {super.key});
  final Json r;

  @override
  Widget build(BuildContext context) {
    final meta = [
      if (r.iN('minutes') != null) '${r.i('minutes')} min',
      if (r.iN('servings') != null)
        '${r.i('servings')} porzion${r.i('servings') == 1 ? 'e' : 'i'}',
      if (r.iN('kcal') != null) '${r.i('kcal')} kcal',
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        if (meta.isNotEmpty)
          Wrap(spacing: 6, children: meta.map((m) => Pill(m)).toList()),
        if (r.strs('tags').isNotEmpty) ...[
          const SizedBox(height: 6),
          Wrap(
            spacing: 6,
            runSpacing: 4,
            children: r
                .strs('tags')
                .map((t) => Pill(t, color: AlfredColors.muted))
                .toList(),
          ),
        ],
        const SizedBox(height: 12),
        const Text(
          'Ingredienti',
          style: TextStyle(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 4),
        for (final ing in r.objs('ingredients'))
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 2),
            child: Row(
              children: [
                const Text('•  ', style: TextStyle(color: AlfredColors.orange)),
                Expanded(child: Text(ing.s('name'))),
                Text(
                  ing.s('quantity'),
                  style: const TextStyle(color: AlfredColors.muted),
                ),
              ],
            ),
          ),
        const SizedBox(height: 12),
        const Text(
          'Preparazione',
          style: TextStyle(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 4),
        for (final (n, step) in r.strs('steps').indexed)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 3),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                SizedBox(
                  width: 24,
                  child: Text(
                    '${n + 1}.',
                    style: const TextStyle(
                      color: AlfredColors.orange,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
                Expanded(
                  child: Text(step, style: const TextStyle(height: 1.4)),
                ),
              ],
            ),
          ),
        if (r.strs('tips').isNotEmpty) ...[
          const SizedBox(height: 12),
          const Text('Consigli', style: TextStyle(fontWeight: FontWeight.w700)),
          for (final t in r.strs('tips'))
            Text('• $t', style: const TextStyle(height: 1.4)),
        ],
      ],
    );
  }
}

/// Dialog della ricetta: ⭐ Salva nel ricettario di famiglia.
Future<void> showRecipeDialog(BuildContext context, AlfredState st, Json r) {
  return showDialog(
    context: context,
    builder: (c) => AlertDialog(
      title: Text(r.s('title')),
      content: SizedBox(
        width: 560,
        child: SingleChildScrollView(
          child: SelectionArea(child: RecipeView(r)),
        ),
      ),
      actions: [
        if (!r.b('saved'))
          TextButton.icon(
            icon: const Icon(Icons.star_outline_rounded),
            label: const Text('Salva nel ricettario'),
            onPressed: () {
              if (r.iN('id') != null) {
                st.recipeOp('save', r.i('id'));
              } else {
                st.saveNewRecipe(r);
              }
              Navigator.pop(c);
            },
          ),
        FilledButton(
          onPressed: () => Navigator.pop(c),
          child: const Text('Chiudi'),
        ),
      ],
    ),
  );
}

// ---------------------------------------------------------------- esercizio
class ExerciseView extends StatelessWidget {
  const ExerciseView(this.x, {super.key});
  final Json x;

  Widget _list(String title, List<String> items, {bool numbered = false}) {
    if (items.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
          for (final (n, it) in items.indexed)
            Text(
              numbered ? '${n + 1}. $it' : '• $it',
              style: const TextStyle(height: 1.4),
            ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Wrap(
          spacing: 6,
          runSpacing: 4,
          children: [
            ...x.strs('muscles').map((m) => Pill(m)),
            ...x
                .strs('equipment')
                .map((m) => Pill(m, color: AlfredColors.muted)),
          ],
        ),
        _list('Posizione di partenza', x.strs('setup')),
        _list('Esecuzione', x.strs('steps'), numbered: true),
        if (x.sn('breathing') != null)
          _list('Respirazione', [x.s('breathing')]),
        _list('Errori comuni', x.strs('mistakes')),
        if (x.sn('easier') != null) _list('Più facile', [x.s('easier')]),
        if (x.sn('harder') != null) _list('Più difficile', [x.s('harder')]),
        _list('Sicurezza', x.strs('safety')),
      ],
    );
  }
}

/// Dialog che segue una richiesta in corso (ricetta o esercizio) finché arriva la risposta.
Future<void> showFetchDialog(
  BuildContext context,
  AlfredState st, {
  required bool recipe,
}) async {
  await showDialog(
    context: context,
    builder: (c) => ListenableBuilder(
      listenable: st,
      builder: (c, _) {
        final f = recipe ? st.recipe : st.exercise;
        if (f == null) return const SizedBox.shrink();
        Widget body;
        if (f.loading) {
          body = const Padding(
            padding: EdgeInsets.all(24),
            child: Row(
              children: [
                SizedBox(
                  width: 22,
                  height: 22,
                  child: CircularProgressIndicator(strokeWidth: 2.5),
                ),
                SizedBox(width: 14),
                Text('Alfred sta preparando la spiegazione…'),
              ],
            ),
          );
        } else if (f.error != null) {
          body = Text(
            f.error!,
            style: const TextStyle(color: AlfredColors.danger),
          );
        } else {
          body = SelectionArea(
            child: recipe ? RecipeView(f.data!) : ExerciseView(f.data!),
          );
        }
        return AlertDialog(
          title: Text(f.title),
          content: SizedBox(
            width: 560,
            child: SingleChildScrollView(child: body),
          ),
          actions: [
            if (recipe && f.data != null)
              TextButton.icon(
                icon: const Icon(Icons.star_outline_rounded),
                label: const Text('Salva nel ricettario'),
                onPressed: () {
                  st.saveNewRecipe(f.data!);
                  Navigator.pop(c);
                },
              ),
            FilledButton(
              onPressed: () => Navigator.pop(c),
              child: const Text('Chiudi'),
            ),
          ],
        );
      },
    ),
  );
  if (recipe) {
    st.dismissRecipe();
  } else {
    st.dismissExercise();
  }
}

// ---------------------------------------------------------------- resoconto
class ReportView extends StatelessWidget {
  const ReportView(this.r, {super.key});
  final Json r;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        for (final sec in r.objs('sections'))
          Padding(
            padding: const EdgeInsets.only(bottom: 14),
            child: Panel(
              title: '${sec.s('emoji')} ${sec.s('label')}'.trim(),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (sec.objs('stats').isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 10),
                      child: Wrap(
                        spacing: 10,
                        runSpacing: 8,
                        children: [
                          for (final s in sec.objs('stats'))
                            Container(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 12,
                                vertical: 8,
                              ),
                              decoration: BoxDecoration(
                                color: AlfredColors.orange.withValues(
                                  alpha: 0.08,
                                ),
                                borderRadius: BorderRadius.circular(10),
                              ),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    s.s('value'),
                                    style: const TextStyle(
                                      fontWeight: FontWeight.w700,
                                      fontSize: 16,
                                    ),
                                  ),
                                  Text(
                                    s.s('label'),
                                    style: const TextStyle(
                                      fontSize: 12,
                                      color: AlfredColors.muted,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                        ],
                      ),
                    ),
                  MarkdownView(sec.s('text')),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

Future<void> showReportDialog(BuildContext context, Json r) => showDialog(
  context: context,
  builder: (c) => AlertDialog(
    title: Text(r.s('title', monthName(r.s('month')))),
    content: SizedBox(
      width: 720,
      child: SingleChildScrollView(child: SelectionArea(child: ReportView(r))),
    ),
    actions: [
      FilledButton(
        onPressed: () => Navigator.pop(c),
        child: const Text('Chiudi'),
      ),
    ],
  ),
);

// ---------------------------------------------------------------- disegni dell'Officina
class DrawingThumb extends StatelessWidget {
  const DrawingThumb(this.d, {super.key, this.onTap});
  final Json d;
  final VoidCallback? onTap;

  static const kinds = {
    'collegamenti': 'Collegamenti',
    'blocchi': 'Schema a blocchi',
    'vista': 'Vista quotata',
    'prodotto': 'Design del prodotto',
  };

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(12),
      child: SizedBox(
        width: 230,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Container(
              height: 150,
              width: 230,
              clipBehavior: Clip.antiAlias,
              decoration: BoxDecoration(
                color: Colors.white,
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: Theme.of(context).dividerColor),
              ),
              child: SvgPicture.string(d.s('svg'), fit: BoxFit.contain),
            ),
            const SizedBox(height: 4),
            Text(
              d.s('title'),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontWeight: FontWeight.w600),
            ),
            Text(
              kinds[d.s('kind')] ?? d.s('kind'),
              style: const TextStyle(fontSize: 12, color: AlfredColors.muted),
            ),
          ],
        ),
      ),
    );
  }
}

/// Disegno a tutta finestra: rotellina o pizzico per ingrandire, trascina per spostarti.
Future<void> showDrawing(
  BuildContext context,
  Json d, {
  VoidCallback? onDelete,
}) => showDialog(
  context: context,
  builder: (c) => Dialog.fullscreen(
    child: Scaffold(
      appBar: AppBar(
        title: Text(d.s('title')),
        actions: [
          IconButton(
            tooltip: 'Salva SVG sul PC',
            icon: const Icon(Icons.download_rounded),
            onPressed: () => saveTextFile(
              c,
              '${safeFileName(d.s('title'), 'disegno')}.svg',
              d.s('svg'),
              label: 'SVG',
              extensions: ['svg'],
            ),
          ),
          if (onDelete != null)
            IconButton(
              tooltip: 'Elimina',
              icon: const Icon(
                Icons.delete_outline_rounded,
                color: AlfredColors.danger,
              ),
              onPressed: () async {
                if (await confirm(
                  c,
                  'Eliminare «${d.s('title')}»?',
                  'Puoi sempre chiedere all\'Officina di rifarlo.',
                )) {
                  onDelete();
                  if (c.mounted) Navigator.pop(c);
                }
              },
            ),
          const SizedBox(width: 8),
        ],
      ),
      body: Container(
        color: Colors.white,
        child: Column(
          children: [
            Expanded(
              child: InteractiveViewer(
                minScale: 0.5,
                maxScale: 10,
                boundaryMargin: const EdgeInsets.all(400),
                child: Center(
                  child: SvgPicture.string(d.s('svg'), fit: BoxFit.contain),
                ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.all(8),
              child: Text(
                d.sn('file') != null
                    ? 'Sul server: ${d.s('file')} · rotellina per ingrandire'
                    : 'Rotellina per ingrandire',
                style: const TextStyle(color: AlfredColors.muted, fontSize: 12),
              ),
            ),
          ],
        ),
      ),
    ),
  ),
);

// ---------------------------------------------------------------- consenso: prenotazioni e azioni
/// Riquadro in basso a destra: prenotazione del concierge o azione (evento, email) da confermare.
/// Niente viene eseguito senza il clic su "Conferma".
class ConsentPanel extends StatelessWidget {
  const ConsentPanel({super.key, required this.st});
  final AlfredState st;

  @override
  Widget build(BuildContext context) {
    final items = <Widget>[];
    final b = st.booking;
    if (b != null) items.add(_flow(context, b, booking: true));
    final a = st.action;
    if (a != null) items.add(_flow(context, a, booking: false));
    if (items.isEmpty) return const SizedBox.shrink();
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.end,
      children: [
        for (final w in items)
          Padding(padding: const EdgeInsets.only(top: 10), child: w),
      ],
    );
  }

  Widget _flow(BuildContext context, ConsentFlow f, {required bool booking}) {
    final d = f.data;
    final title = booking ? 'Prenotazione' : d.s('title', 'Azione');
    Widget body = const SizedBox.shrink();
    List<Widget> buttons = const [];
    switch (f.step) {
      case FlowStep.requesting:
        body = Row(
          children: [
            const SizedBox(
              width: 18,
              height: 18,
              child: CircularProgressIndicator(strokeWidth: 2),
            ),
            const SizedBox(width: 10),
            Expanded(child: Text('Preparo la proposta per ${d.s('title')}…')),
          ],
        );
        buttons = [
          TextButton(
            onPressed: booking ? st.cancelBooking : st.cancelAction,
            child: const Text('Annulla'),
          ),
        ];
      case FlowStep.proposed:
        body = Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (booking && d.sn('title') != null)
              Text(
                d.s('title'),
                style: const TextStyle(fontWeight: FontWeight.w600),
              ),
            Text(d.s('summary'), style: const TextStyle(height: 1.4)),
            for (final x in d.strs('details'))
              Text('• $x', style: const TextStyle(color: AlfredColors.muted)),
            if (d.sn('priceText') != null) Text('Prezzo: ${d.s('priceText')}'),
            if (d.sn('cancellation') != null)
              Text(
                'Cancellazione: ${d.s('cancellation')}',
                style: const TextStyle(color: AlfredColors.muted),
              ),
          ],
        );
        buttons = [
          TextButton(
            onPressed: booking ? st.cancelBooking : st.cancelAction,
            child: const Text('Annulla'),
          ),
          FilledButton(
            onPressed: booking ? st.confirmBooking : st.confirmAction,
            child: const Text('Conferma'),
          ),
        ];
      case FlowStep.executing:
        body = const Row(
          children: [
            SizedBox(
              width: 18,
              height: 18,
              child: CircularProgressIndicator(strokeWidth: 2),
            ),
            SizedBox(width: 10),
            Text('Eseguo…'),
          ],
        );
        buttons = const [];
      case FlowStep.done:
        body = Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              f.message.isEmpty ? 'Fatto' : f.message,
              style: const TextStyle(height: 1.4),
            ),
            if (d.sn('reference') != null) Text('Codice: ${d.s('reference')}'),
          ],
        );
        buttons = [
          if (d.sn('url') != null)
            TextButton(
              onPressed: () => openLink(d.s('url')),
              child: const Text('Apri'),
            ),
          FilledButton(
            onPressed: booking ? st.cancelBooking : st.dismissAction,
            child: const Text('Chiudi'),
          ),
        ];
      case FlowStep.failed:
        body = Text(
          f.message,
          style: const TextStyle(color: AlfredColors.danger),
        );
        buttons = [
          FilledButton(
            onPressed: booking ? st.cancelBooking : st.dismissAction,
            child: const Text('Chiudi'),
          ),
        ];
    }
    return Material(
      elevation: 8,
      borderRadius: BorderRadius.circular(16),
      color: Theme.of(context).cardTheme.color,
      child: Container(
        width: 380,
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: AlfredColors.orange.withValues(alpha: 0.5)),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          mainAxisSize: MainAxisSize.min,
          children: [
            Row(
              children: [
                Icon(
                  booking
                      ? Icons.event_available_rounded
                      : Icons.verified_user_outlined,
                  color: AlfredColors.orange,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    title,
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            body,
            if (buttons.isNotEmpty) ...[
              const SizedBox(height: 10),
              Row(
                mainAxisAlignment: MainAxisAlignment.end,
                children: [
                  for (final w in buttons)
                    Padding(padding: const EdgeInsets.only(left: 8), child: w),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}

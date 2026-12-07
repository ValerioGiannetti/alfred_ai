import 'package:flutter/material.dart';

import '../../core/util.dart';
import '../../state/alfred_state.dart';
import '../theme.dart';
import '../widgets/common.dart';
import '../widgets/markdown.dart';

const _kindLabel = {
  'openalex': 'studio · OpenAlex',
  'arxiv': 'preprint · arXiv',
  'pubmed': 'studio · PubMed',
  'leggi': 'fonte ufficiale',
  'crawl': 'sito esplorato',
};

/// Ricerche approfondite: elenco a sinistra, rapporto a destra.
class ResearchScreen extends StatefulWidget {
  const ResearchScreen({super.key, required this.st});
  final AlfredState st;

  @override
  State<ResearchScreen> createState() => ResearchScreenState();
}

class ResearchScreenState extends State<ResearchScreen> {
  AlfredState get st => widget.st;

  /// Apre una ricerca (anche dalla card in chat).
  void open(int id) => st.showResearch(id);

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: st,
      builder: (context, _) {
        final list = st.researches;
        final open = st.openResearch;
        return AppPage(
          title: 'Ricerche',
          subtitle: 'Alfred legge decine di fonti e ti scrive un rapporto con le citazioni',
          actions: [
            FilledButton.icon(
              icon: const Icon(Icons.add_rounded, size: 18),
              label: const Text('Nuova ricerca'),
              onPressed: () => _newResearch(context),
            ),
          ],
          child: list == null
              ? const EmptyState(
                  icon: Icons.travel_explore_outlined,
                  text: 'Carico le ricerche…',
                )
              : list.isEmpty
              ? EmptyState(
                  icon: Icons.travel_explore_outlined,
                  text:
                      'Nessuna ricerca. Chiedine una: "fai una ricerca approfondita sulle pompe di calore per '
                      'una casa del 1970".',
                  action: FilledButton(
                    onPressed: () => _newResearch(context),
                    child: const Text('Nuova ricerca'),
                  ),
                )
              : Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    SizedBox(
                      width: 330,
                      child: ListView(
                        padding: const EdgeInsets.all(16),
                        children: [
                          for (final r in list)
                            _tile(r, selected: open?.iN('id') == r.iN('id')),
                        ],
                      ),
                    ),
                    const VerticalDivider(width: 1),
                    Expanded(
                      child: open == null
                          ? const EmptyState(
                              icon: Icons.article_outlined,
                              text: 'Scegli una ricerca finita per leggere il rapporto.',
                            )
                          : _report(context, open),
                    ),
                  ],
                ),
        );
      },
    );
  }

  Widget _tile(Json r, {required bool selected}) {
    final status = r.s('status');
    final running = status == 'queued' || status == 'running';
    return ListTile(
      selected: selected,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
      leading: running
          ? const SizedBox(
              width: 20,
              height: 20,
              child: CircularProgressIndicator(strokeWidth: 2),
            )
          : Icon(
              status == 'failed'
                  ? Icons.error_outline_rounded
                  : Icons.article_outlined,
              color: status == 'failed'
                  ? AlfredColors.danger
                  : AlfredColors.orange,
            ),
      title: Text(
        r.s('title', r.s('question')),
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
      ),
      subtitle: Text(
        running
            ? (r.sn('phase') ?? 'in coda')
            : status == 'failed'
            ? (r.sn('error') ?? 'non riuscita')
            : [
                dateMs(r.i('created')),
                r.s('depth'),
                if (r.b('deepWeb')) 'deep web',
                if (r.i('sources') > 0) '${r.i('sources')} fonti',
                if (r.sn('filePath') != null) 'sul server',
              ].join(' · '),
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
      ),
      onTap: status == 'done' ? () => open(r.i('id')) : null,
      trailing: IconButton(
        tooltip: 'Elimina',
        icon: const Icon(Icons.delete_outline_rounded, size: 18),
        onPressed: () async {
          if (await confirm(
            context,
            'Eliminare la ricerca?',
            r.s('title', r.s('question')),
          )) {
            st.researchOp(r.i('id'), 'delete');
          }
        },
      ),
    );
  }

  Widget _report(BuildContext context, Json r) {
    final sources = r.objs('sourceList');
    final title = r.s('title', r.s('question'));
    return SelectionArea(
      child: ListView(
        padding: const EdgeInsets.fromLTRB(32, 24, 32, 32),
        children: [
          Row(
            children: [
              Expanded(
                child: Wrap(
                  spacing: 6,
                  runSpacing: 4,
                  children: [
                    Pill(r.s('depth')),
                    if (r.b('deepWeb'))
                      const Pill(
                        'deep web: banche dati e siti esplorati',
                        color: AlfredColors.orangeDark,
                      ),
                    if (r.sn('filePath') != null)
                      Pill(
                        'sul server: ${r.s('filePath')}',
                        color: AlfredColors.online,
                      ),
                  ],
                ),
              ),
              if (r.sn('filePath') == null)
                TextButton.icon(
                  icon: const Icon(Icons.cloud_upload_outlined, size: 18),
                  label: const Text('Salva sul server'),
                  onPressed: () => st.researchOp(r.i('id'), 'save'),
                ),
              TextButton.icon(
                icon: const Icon(Icons.download_rounded, size: 18),
                label: const Text('Salva sul PC'),
                onPressed: () {
                  final md = StringBuffer(r.s('report'));
                  if (sources.isNotEmpty &&
                      !r.s('report').contains('## Fonti')) {
                    md.writeln('\n\n## Fonti\n');
                    for (final s in sources) {
                      md.writeln(
                        '${s.i('n')}. [${s.s('title', s.s('url'))}](${s.s('url')})',
                      );
                    }
                  }
                  saveTextFile(
                    context,
                    '${safeFileName(title, 'ricerca')}.md',
                    md.toString(),
                    label: 'Markdown',
                    extensions: ['md'],
                  );
                },
              ),
              IconButton(
                tooltip: 'Chiudi',
                icon: const Icon(Icons.close_rounded),
                onPressed: st.closeResearch,
              ),
            ],
          ),
          const SizedBox(height: 12),
          MarkdownView(r.s('report'), fontSize: 15),
          if (sources.isNotEmpty && !r.s('report').contains('## Fonti')) ...[
            const Divider(height: 32),
            const Text(
              'Fonti',
              style: TextStyle(fontWeight: FontWeight.w700, fontSize: 16),
            ),
            for (final s in sources)
              ListTile(
                dense: true,
                leading: Text(
                  '${s.i('n')}',
                  style: const TextStyle(
                    color: AlfredColors.orange,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                title: Text(s.s('title', s.s('url'))),
                subtitle: Text(
                  [
                    s.s('url'),
                    if (_kindLabel[s.s('kind')] != null)
                      _kindLabel[s.s('kind')]!,
                  ].join(' · '),
                ),
                onTap: () => openLink(s.s('url')),
              ),
          ],
        ],
      ),
    );
  }

  Future<void> _newResearch(BuildContext context) async {
    final topic = TextEditingController();
    String depth = 'normale';
    bool deep = false;
    bool save = false;
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, set) => AlertDialog(
          title: const Text('Nuova ricerca approfondita'),
          content: SizedBox(
            width: 480,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                TextField(
                  controller: topic,
                  autofocus: true,
                  maxLines: 3,
                  decoration: const InputDecoration(
                    labelText: 'Su cosa?',
                    hintText: 'es. integratori di magnesio e sonno',
                  ),
                ),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 6,
                  children: [
                    for (final d in const ['rapida', 'normale', 'approfondita'])
                      ChoiceChip(
                        label: Text(capitalize(d)),
                        selected: depth == d,
                        onSelected: (_) => set(() => depth = d),
                      ),
                  ],
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Ricerca deep web'),
                  subtitle: const Text(
                    'Anche banche dati (studi scientifici, PubMed, leggi) e siti esplorati a fondo',
                  ),
                  value: deep,
                  onChanged: (v) => set(() => deep = v),
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Salva il file sul server'),
                  value: save,
                  onChanged: (v) => set(() => save = v),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(c, false),
              child: const Text('Annulla'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(c, true),
              child: const Text('Avvia'),
            ),
          ],
        ),
      ),
    );
    final t = topic.text.trim();
    topic.dispose();
    if (ok != true || t.isEmpty) return;
    final how = switch (depth) {
      'rapida' => 'rapida',
      'approfondita' => 'molto approfondita',
      _ => 'approfondita',
    };
    final where = deep ? ' nel deep web (banche dati e siti esplorati)' : '';
    st.sendChat(
      'Fai una ricerca $how$where su: $t${save ? '. Salvala come file sul server.' : ''}',
    );
    st.toast('Ricerca chiesta ad Alfred: la vedi qui mentre avanza');
  }
}

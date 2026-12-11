import 'dart:io';

import 'package:file_selector/file_selector.dart';
import 'package:flutter/material.dart';

import '../../core/util.dart';
import '../../state/alfred_state.dart';
import '../theme.dart';
import '../widgets/cards.dart';
import '../widgets/common.dart';
import '../widgets/markdown.dart';
import '../widgets/model3d.dart';

const _partStatus = ['da comprare', 'ordinato', 'preso'];
const _projStatus = {
  'active': 'In corso',
  'paused': 'In pausa',
  'done': 'Finito',
};
const _noteExt = {
  'cpp': 'cpp',
  'c': 'c',
  'arduino': 'ino',
  'ino': 'ino',
  'python': 'py',
  'py': 'py',
  'micropython': 'py',
  'javascript': 'js',
  'js': 'js',
  'typescript': 'ts',
  'yaml': 'yaml',
  'json': 'json',
  'bash': 'sh',
  'sh': 'sh',
  'html': 'html',
  'css': 'css',
  'kotlin': 'kt',
  'java': 'java',
  'dart': 'dart',
  'markdown': 'md',
  'md': 'md',
};

/// Officina: progetti da costruire con componenti, passi, codice, note e disegni.
class ProjectsScreen extends StatefulWidget {
  const ProjectsScreen({super.key, required this.st});
  final AlfredState st;

  @override
  State<ProjectsScreen> createState() => _ProjectsScreenState();
}

class _ProjectsScreenState extends State<ProjectsScreen> {
  int? _selected;

  AlfredState get st => widget.st;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: st,
      builder: (context, _) {
        final list = st.projects;
        final sel =
            list?.where((p) => p.iN('id') == _selected).firstOrNull ??
            list?.firstOrNull;
        return AppPage(
          title: 'Officina',
          subtitle:
              'Progetti da costruire: componenti, passi, codice e disegni',
          child: list == null
              ? const EmptyState(
                  icon: Icons.build_outlined,
                  text: 'Carico i progetti…',
                )
              : list.isEmpty
              ? const EmptyState(
                  icon: Icons.build_outlined,
                  text:
                      'Nessun progetto. Chiedi all\'Officina in chat: "voglio costruire un bracciale con '
                      'accelerometro e GPS che manda i dati a Health Connect".',
                )
              : Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    SizedBox(
                      width: 270,
                      child: ListView(
                        padding: const EdgeInsets.all(16),
                        children: [
                          for (final p in list)
                            ListTile(
                              selected: identical(p, sel),
                              shape: RoundedRectangleBorder(
                                borderRadius: BorderRadius.circular(10),
                              ),
                              title: Text(p.s('title')),
                              subtitle: Text(
                                [
                                  _projStatus[p.s('status')] ?? p.s('status'),
                                  if (p.dN('cost') != null && p.dN('cost')! > 0)
                                    euro(p.dN('cost')),
                                ].join(' · '),
                              ),
                              onTap: () =>
                                  setState(() => _selected = p.i('id')),
                            ),
                        ],
                      ),
                    ),
                    const VerticalDivider(width: 1),
                    Expanded(
                      child: sel == null
                          ? const SizedBox.shrink()
                          : _detail(context, sel),
                    ),
                  ],
                ),
        );
      },
    );
  }

  Widget _detail(BuildContext context, Json p) {
    final pid = p.i('id');
    final drawings = p.objs('drawings')
      ..sort(
        (a, b) =>
            (a.s('kind') == 'prodotto' ? 0 : 1) -
            (b.s('kind') == 'prodotto' ? 0 : 1),
      );
    final steps = p.objs('steps');
    final parts = p.objs('parts');
    final notes = p.objs('notes');
    return SelectionArea(
      child: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      p.s('title'),
                      style: Theme.of(context).textTheme.titleLarge
                          ?.copyWith(fontWeight: FontWeight.w700),
                    ),
                    if (p.sn('goal') != null)
                      Text(
                        p.s('goal'),
                        style: const TextStyle(color: AlfredColors.muted),
                      ),
                    if (p.sn('folder') != null)
                      Padding(
                        padding: const EdgeInsets.only(top: 4),
                        child: Text(
                          'Sul server: progetti/${p.s('folder')}',
                          style: const TextStyle(
                            fontSize: 12.5,
                            color: AlfredColors.muted,
                            fontFamily: 'Consolas',
                          ),
                        ),
                      ),
                  ],
                ),
              ),
              SegmentedButton<String>(
                segments: [
                  for (final e in _projStatus.entries)
                    ButtonSegment(value: e.key, label: Text(e.value)),
                ],
                selected: {p.s('status', 'active')},
                onSelectionChanged: (s) => st.projectUpdate({
                  'op': 'status',
                  'projectId': pid,
                  'status': s.first,
                }),
              ),
              const SizedBox(width: 8),
              PopupMenuButton<String>(
                onSelected: (v) async {
                  if (v == 'export') {
                    await _export(context, p);
                  } else if (v == 'delete' &&
                      await confirm(
                        context,
                        'Eliminare il progetto?',
                        'Componenti, passi, note e disegni si perdono, anche sul server.',
                      )) {
                    st.projectUpdate({'op': 'delete', 'projectId': pid});
                  }
                },
                itemBuilder: (_) => const [
                  PopupMenuItem(
                    value: 'export',
                    child: Text('Scarica tutto in una cartella del PC'),
                  ),
                  PopupMenuItem(
                    value: 'delete',
                    child: Text('Elimina progetto'),
                  ),
                ],
              ),
            ],
          ),
          if (p.sn('nextStep') != null)
            Container(
              margin: const EdgeInsets.only(top: 12),
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: AlfredColors.orangeSoft,
                borderRadius: BorderRadius.circular(10),
              ),
              child: Row(
                children: [
                  const Icon(Icons.flag_outlined, color: AlfredColors.orange),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      'Prossimo passo: ${p.s('nextStep')}',
                      style: const TextStyle(color: Colors.black87),
                    ),
                  ),
                ],
              ),
            ),
          const SizedBox(height: 18),
          if (p.objs('models').isNotEmpty) ...[
            Panel(
              title: 'Modelli 3D',
              child: Wrap(
                spacing: 14,
                runSpacing: 14,
                children: [
                  for (final m in p.objs('models'))
                    ModelCard(
                      st,
                      m,
                      onDelete: () => st.projectUpdate({
                        'op': 'cad_delete',
                        'projectId': pid,
                        'itemId': m.i('id'),
                      }),
                    ),
                ],
              ),
            ),
            const SizedBox(height: 18),
          ],
          Panel(
            title: 'Disegni',
            child: drawings.isEmpty
                ? Align(
                    alignment: Alignment.centerLeft,
                    child: TextButton.icon(
                      icon: const Icon(Icons.draw_outlined),
                      label: const Text('Chiedi all\'Officina di disegnarlo'),
                      onPressed: () {
                        st.sendChat(
                          'Fai i disegni del progetto «${p.s('title')}»: schema a blocchi, collegamenti, '
                          'vista quotata e, se è un prodotto, il suo design',
                        );
                        st.toast(
                          'Chiesto in chat: i disegni arrivano qui appena pronti',
                        );
                      },
                    ),
                  )
                : Wrap(
                    spacing: 14,
                    runSpacing: 14,
                    children: [
                      for (final d in drawings)
                        DrawingThumb(
                          d,
                          onTap: () => showDrawing(
                            context,
                            d,
                            onDelete: () => st.projectUpdate({
                              'op': 'drawing_delete',
                              'projectId': pid,
                              'itemId': d.i('id'),
                            }),
                          ),
                        ),
                    ],
                  ),
          ),
          const SizedBox(height: 16),
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Panel(
                  title:
                      'Passi (${steps.where((s) => s.b('done')).length}/${steps.length})',
                  child: Column(
                    children: [
                      for (final s in steps)
                        CheckboxListTile(
                          dense: true,
                          contentPadding: EdgeInsets.zero,
                          controlAffinity: ListTileControlAffinity.leading,
                          value: s.b('done'),
                          onChanged: (_) => st.projectUpdate({
                            'op': 'step',
                            'projectId': pid,
                            'idx': s.i('idx'),
                            'done': !s.b('done'),
                          }),
                          title: Text(
                            '${s.i('idx')}. ${s.s('title')}',
                            style: TextStyle(
                              decoration: s.b('done')
                                  ? TextDecoration.lineThrough
                                  : null,
                            ),
                          ),
                          subtitle: s.sn('detail') != null
                              ? Text(s.s('detail'))
                              : null,
                          secondary: IconButton(
                            icon: const Icon(Icons.close_rounded, size: 16),
                            tooltip: 'Togli il passo',
                            onPressed: () => st.projectUpdate({
                              'op': 'step_delete',
                              'projectId': pid,
                              'itemId': s.i('idx'),
                            }),
                          ),
                        ),
                    ],
                  ),
                ),
              ),
              const SizedBox(width: 16),
              Expanded(
                child: Panel(
                  title: 'Componenti',
                  trailing: Text(
                    '${euro(p.dN('cost'))}${(p.dN('toBuy') ?? 0) > 0 ? ' · da comprare ${euro(p.dN('toBuy'))}' : ''}',
                    style: const TextStyle(color: AlfredColors.muted),
                  ),
                  child: Column(
                    children: [
                      for (final part in parts)
                        ListTile(
                          dense: true,
                          contentPadding: EdgeInsets.zero,
                          title: Text(
                            '${part.i('qty', 1)} × ${part.s('name')}',
                          ),
                          subtitle: Text(
                            [
                              if (part.dN('price') != null)
                                euro(part.dN('price')),
                              if (part.sn('notes') != null) part.s('notes'),
                            ].join(' · '),
                          ),
                          trailing: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              if (part.sn('url') != null)
                                IconButton(
                                  tooltip: 'Apri il negozio',
                                  icon: const Icon(
                                    Icons.open_in_new_rounded,
                                    size: 18,
                                  ),
                                  onPressed: () => openLink(part.s('url')),
                                ),
                              DropdownButton<String>(
                                value: _partStatus.contains(part.s('status'))
                                    ? part.s('status')
                                    : _partStatus.first,
                                underline: const SizedBox.shrink(),
                                items: [
                                  for (final s in _partStatus)
                                    DropdownMenuItem(value: s, child: Text(s)),
                                ],
                                onChanged: (v) => st.projectUpdate({
                                  'op': 'part',
                                  'projectId': pid,
                                  'partId': part.i('id'),
                                  'status': v,
                                }),
                              ),
                              IconButton(
                                tooltip: 'Togli',
                                icon: const Icon(Icons.close_rounded, size: 16),
                                onPressed: () => st.projectUpdate({
                                  'op': 'part_delete',
                                  'projectId': pid,
                                  'itemId': part.i('id'),
                                }),
                              ),
                            ],
                          ),
                        ),
                    ],
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 16),
          if (notes.isNotEmpty)
            Panel(
              title: 'Codice, schemi e note',
              child: Column(
                children: [
                  for (final n in notes)
                    ExpansionTile(
                      tilePadding: EdgeInsets.zero,
                      leading: Icon(switch (n.s('kind')) {
                        'codice' => Icons.code_rounded,
                        'schema' => Icons.schema_outlined,
                        'fonte' => Icons.link_rounded,
                        _ => Icons.notes_rounded,
                      }),
                      title: Text(n.s('title')),
                      subtitle: Text(
                        n.sn('filename') ?? capitalize(n.s('kind')),
                        style: const TextStyle(
                          fontSize: 12,
                          fontFamily: 'Consolas',
                        ),
                      ),
                      children: [
                        Align(
                          alignment: Alignment.centerRight,
                          child: Wrap(
                            spacing: 4,
                            children: [
                              TextButton.icon(
                                icon: const Icon(Icons.copy_rounded, size: 16),
                                label: const Text('Copia'),
                                onPressed: () => copyText(context, n.s('body')),
                              ),
                              TextButton.icon(
                                icon: const Icon(
                                  Icons.download_rounded,
                                  size: 16,
                                ),
                                label: const Text('Salva sul PC'),
                                onPressed: () => saveTextFile(
                                  context,
                                  _noteFile(n).split('/').last,
                                  n.s('body'),
                                ),
                              ),
                              TextButton.icon(
                                icon: const Icon(
                                  Icons.delete_outline_rounded,
                                  size: 16,
                                  color: AlfredColors.danger,
                                ),
                                label: const Text(
                                  'Elimina',
                                  style: TextStyle(color: AlfredColors.danger),
                                ),
                                onPressed: () async {
                                  if (await confirm(
                                    context,
                                    'Eliminare la nota?',
                                    n.s('title'),
                                  )) {
                                    st.projectUpdate({
                                      'op': 'note_delete',
                                      'projectId': pid,
                                      'itemId': n.i('id'),
                                    });
                                  }
                                },
                              ),
                            ],
                          ),
                        ),
                        n.s('kind') == 'codice'
                            ? MarkdownView('```\n${n.s('body')}\n```')
                            : Padding(
                                padding: const EdgeInsets.only(bottom: 12),
                                child: MarkdownView(n.s('body')),
                              ),
                      ],
                    ),
                ],
              ),
            ),
        ],
      ),
    );
  }

  /// Percorso del file della nota nella cartella del progetto (come sul server).
  String _noteFile(Json n) {
    final f = n.sn('filename');
    if (f != null && !f.contains('..')) return f;
    final ext =
        _noteExt[(n.sn('lang') ?? '').toLowerCase()] ??
        (n.s('kind') == 'codice' ? 'txt' : 'md');
    final dir = n.s('kind') == 'codice' ? 'codice' : 'note';
    return '$dir/${safeFileName(n.s('title'), 'nota-${n.i('id')}').replaceAll(' ', '-').toLowerCase()}.$ext';
  }

  /// "Scarica tutto": README, componenti, note e disegni in una cartella del PC.
  Future<void> _export(BuildContext context, Json p) async {
    final base = await getDirectoryPath(confirmButtonText: 'Salva qui');
    if (base == null) return;
    final root = Directory(
      '$base${Platform.pathSeparator}${safeFileName(p.s('title'), 'progetto')}',
    );
    Future<void> write(String rel, String content) async {
      final f = File(
        '${root.path}${Platform.pathSeparator}${rel.replaceAll('/', Platform.pathSeparator)}',
      );
      await f.parent.create(recursive: true);
      await f.writeAsString(content);
    }

    final readme = StringBuffer()
      ..writeln('# ${p.s('title')}')
      ..writeln()
      ..writeln(p.s('goal'))
      ..writeln()
      ..writeln(
        'Stato: ${_projStatus[p.s('status')] ?? p.s('status')} · costo ${euro(p.dN('cost'))}',
      )
      ..writeln()
      ..writeln('## Passi')
      ..writeln();
    for (final s in p.objs('steps')) {
      readme.writeln(
        '- [${s.b('done') ? 'x' : ' '}] ${s.i('idx')}. ${s.s('title')}${s.sn('detail') != null ? ' — ${s.s('detail')}' : ''}',
      );
    }
    readme
      ..writeln()
      ..writeln('## Componenti')
      ..writeln()
      ..writeln('| Q.tà | Componente | Prezzo | Stato |')
      ..writeln('|---|---|---|---|');
    final csv = StringBuffer('quantita;componente;prezzo;stato;link;note\n');
    for (final part in p.objs('parts')) {
      readme.writeln(
        '| ${part.i('qty', 1)} | ${part.s('name')} | ${euro(part.dN('price'))} | ${part.s('status')} |',
      );
      csv.writeln(
        [
          part.i('qty', 1),
          part.s('name'),
          part.dN('price')?.toStringAsFixed(2).replaceAll('.', ',') ?? '',
          part.s('status'),
          part.s('url'),
          part.s('notes'),
        ].map((v) => '$v'.replaceAll(';', ',')).join(';'),
      );
    }
    final drawings = p.objs('drawings');
    if (drawings.isNotEmpty) {
      readme
        ..writeln()
        ..writeln('## Disegni')
        ..writeln();
    }
    for (final d in drawings) {
      final file =
          d.sn('file') ??
          'disegni/${safeFileName(d.s('title'), 'disegno-${d.i('id')}')}.svg';
      await write(file, d.s('svg'));
      readme.writeln('![${d.s('title')}]($file)\n');
    }
    for (final n in p.objs('notes')) {
      await write(_noteFile(n), n.s('body'));
    }
    await write('README.md', readme.toString());
    await write('componenti.csv', csv.toString());
    if (context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Progetto salvato in ${root.path}'),
          action: SnackBarAction(
            label: 'Apri',
            onPressed: () => openLink(Uri.directory(root.path).toString()),
          ),
        ),
      );
    }
  }
}

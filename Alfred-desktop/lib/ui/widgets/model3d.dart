import 'dart:io';

import 'package:file_selector/file_selector.dart';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../core/util.dart';
import '../../state/alfred_state.dart';
import '../theme.dart';

/// Modelli 3D dell'Officina. I file stanno sul server (/files/cad/{id}/{nome}) e si scaricano con lo stesso
/// token del WebSocket: la tavola PNG si vede qui, il GLB si apre nel visore 3D di Windows, STL e STEP si
/// salvano dove vuoi (slicer, altro CAD).

/// wss://host:porta/ws/agent → https://host:porta
String? httpBase(String wsUrl) {
  final u = wsUrl.trim();
  final scheme = u.startsWith('wss://')
      ? 'https://'
      : u.startsWith('ws://')
          ? 'http://'
          : null;
  if (scheme == null) return null;
  final host = u.substring(u.indexOf('://') + 3).split('/').first;
  return host.isEmpty ? null : '$scheme$host';
}

String? modelUrl(AlfredState st, Json m, String file) {
  final base = httpBase(st.settings.url);
  return base == null ? null : '$base/files/cad/${m.i('id')}/$file';
}

Map<String, String> authHeaders(AlfredState st) =>
    {'Authorization': 'Bearer ${st.settings.token}'};

Future<File?> downloadModelFile(AlfredState st, Json m, String file,
    {String? saveTo}) async {
  final url = modelUrl(st, m, file);
  if (url == null) return null;
  final client = HttpClient()..connectionTimeout = const Duration(seconds: 20);
  try {
    final req = await client.getUrl(Uri.parse(url));
    authHeaders(st).forEach(req.headers.set);
    final res = await req.close();
    if (res.statusCode != 200) return null;
    final path = saveTo ??
        '${Directory.systemTemp.path}${Platform.pathSeparator}alfred-${m.i('id')}-${m.i('updated')}-$file';
    final out = File(path);
    await res.pipe(out.openWrite());
    return out;
  } catch (_) {
    return null;
  } finally {
    client.close();
  }
}

String _fmt(num v) =>
    v % 1 == 0 ? v.toInt().toString() : v.toStringAsFixed(1).replaceAll('.', ',');

class ModelCard extends StatelessWidget {
  const ModelCard(this.st, this.m, {super.key, required this.onDelete});
  final AlfredState st;
  final Json m;
  final VoidCallback onDelete;

  @override
  Widget build(BuildContext context) {
    final url = modelUrl(st, m, 'tavola.png');
    final size = m.nums('size');
    final files = m.strs('files');
    final info = [
      'v${m.i('version')}',
      m.s('material').toUpperCase(),
      if (size.length == 3) '${size.map(_fmt).join(' × ')} mm',
      if (m.dN('mass') != null) '${_fmt(m.dN('mass')!)} g',
    ].join(' · ');
    return SizedBox(
      width: 340,
      child: Card(
        clipBehavior: Clip.antiAlias,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            InkWell(
              onTap: url == null ? null : () => _showSheet(context, url),
              child: Container(
                color: Colors.white,
                height: 210,
                width: double.infinity,
                child: url == null
                    ? const Center(child: Text('Server non configurato'))
                    : Image.network(
                        url,
                        headers: authHeaders(st),
                        fit: BoxFit.cover,
                        errorBuilder: (_, __, ___) =>
                            const Center(child: Text('Tavola non disponibile')),
                      ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 10, 12, 4),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(m.s('title'),
                      style: const TextStyle(fontWeight: FontWeight.w600),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis),
                  Text(info,
                      style: TextStyle(color: AlfredColors.muted, fontSize: 12)),
                  for (final p in m.objs('parts'))
                    Text(
                      '• ${p.s('name')}'
                      '${p.dN('mass') != null ? ' · ${_fmt(p.dN('mass')!)} g' : ''}'
                      '${p.sn('orientation') != null ? ' · stampa ${p.s('orientation')}' : ''}',
                      style: const TextStyle(fontSize: 12),
                    ),
                  for (final w in m.strs('warnings'))
                    Text('⚠ $w',
                        style: TextStyle(fontSize: 12, color: AlfredColors.danger)),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(4, 0, 4, 6),
              child: Row(
                children: [
                  TextButton.icon(
                    icon: const Icon(Icons.view_in_ar_outlined, size: 18),
                    label: const Text('Apri in 3D'),
                    onPressed: () async {
                      final f = await downloadModelFile(st, m, 'modello.glb');
                      if (f == null) {
                        st.toast('Modello non scaricato: controlla la connessione');
                        return;
                      }
                      if (!await launchUrl(Uri.file(f.path))) {
                        st.toast('Nessun visore 3D: apri ${f.path}');
                      }
                    },
                  ),
                  PopupMenuButton<String>(
                    tooltip: 'Salva i file',
                    icon: const Icon(Icons.download_outlined, size: 20),
                    itemBuilder: (_) => [
                      for (final f in files.where((f) =>
                          f.endsWith('.stl') ||
                          f.endsWith('.step') ||
                          f.endsWith('.py') ||
                          f == 'tavola.png'))
                        PopupMenuItem(value: f, child: Text(_label(f))),
                    ],
                    onSelected: (f) async {
                      final loc = await getSaveLocation(
                          suggestedName: '${m.s('name')}-$f');
                      if (loc == null) return;
                      final saved = await downloadModelFile(st, m, f, saveTo: loc.path);
                      st.toast(saved == null ? 'Download non riuscito' : 'Salvato in ${loc.path}');
                    },
                  ),
                  const Spacer(),
                  IconButton(
                    tooltip: 'Elimina il modello',
                    icon: Icon(Icons.delete_outline, color: AlfredColors.danger),
                    onPressed: () async {
                      final ok = await showDialog<bool>(
                        context: context,
                        builder: (c) => AlertDialog(
                          title: Text('Eliminare il modello «${m.s('title')}»?'),
                          content: const Text(
                              'Puoi sempre chiedere all\'Officina di rifarlo.'),
                          actions: [
                            TextButton(
                                onPressed: () => Navigator.pop(c, false),
                                child: const Text('Annulla')),
                            TextButton(
                                onPressed: () => Navigator.pop(c, true),
                                child: const Text('Elimina')),
                          ],
                        ),
                      );
                      if (ok == true) onDelete();
                    },
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  void _showSheet(BuildContext context, String url) {
    showDialog(
      context: context,
      builder: (c) => Dialog(
        backgroundColor: Colors.white,
        child: InteractiveViewer(
          maxScale: 6,
          child: Image.network(url, headers: authHeaders(st)),
        ),
      ),
    );
  }

  static String _label(String f) {
    if (f == 'tavola.png') return 'Tavola (PNG)';
    if (f == 'assieme.step') return 'STEP dell\'assieme (altri CAD)';
    if (f == 'modello.py') return 'Script build123d (.py)';
    if (f.endsWith('.stl')) return 'STL di ${f.substring(0, f.length - 4)} (slicer)';
    return f;
  }
}

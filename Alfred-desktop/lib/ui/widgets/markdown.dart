import 'package:flutter/material.dart';

import '../theme.dart';
import 'common.dart';

/// Markdown essenziale per le risposte di Alfred e i rapporti: titoli, elenchi, citazioni, codice, tabelle
/// (come testo a larghezza fissa), **grassetto**, *corsivo*, `codice` e link. Il testo resta selezionabile
/// se la pagina è dentro un SelectionArea.
class MarkdownView extends StatelessWidget {
  const MarkdownView(this.text, {super.key, this.fontSize = 14.5});

  final String text;
  final double fontSize;

  @override
  Widget build(BuildContext context) {
    final blocks = <Widget>[];
    final lines = text.replaceAll('\r\n', '\n').split('\n');
    final para = <String>[];
    var i = 0;

    void flushPara() {
      if (para.isEmpty) return;
      blocks.add(_rich(context, para.join(' '), fontSize));
      para.clear();
    }

    while (i < lines.length) {
      final raw = lines[i];
      final line = raw.trimRight();
      final t = line.trimLeft();

      if (t.startsWith('```')) {
        flushPara();
        final code = <String>[];
        i++;
        while (i < lines.length && !lines[i].trimLeft().startsWith('```')) {
          code.add(lines[i]);
          i++;
        }
        i++;
        blocks.add(_CodeBlock(code.join('\n')));
        continue;
      }
      if (t.isEmpty) {
        flushPara();
        i++;
        continue;
      }
      final h = RegExp(r'^(#{1,6})\s+(.*)$').firstMatch(t);
      if (h != null) {
        flushPara();
        final level = h.group(1)!.length;
        final size = switch (level) {
          1 => fontSize + 7,
          2 => fontSize + 4,
          3 => fontSize + 2,
          _ => fontSize + 1,
        };
        blocks.add(
          Padding(
            padding: EdgeInsets.only(top: blocks.isEmpty ? 0 : 10, bottom: 2),
            child: _rich(context, h.group(2)!, size, weight: FontWeight.w700),
          ),
        );
        i++;
        continue;
      }
      if (RegExp(r'^(-{3,}|\*{3,}|_{3,})$').hasMatch(t)) {
        flushPara();
        blocks.add(
          const Padding(
            padding: EdgeInsets.symmetric(vertical: 8),
            child: Divider(),
          ),
        );
        i++;
        continue;
      }
      if (t.startsWith('|')) {
        flushPara();
        final rows = <String>[];
        while (i < lines.length && lines[i].trimLeft().startsWith('|')) {
          final r = lines[i].trim();
          if (!RegExp(r'^\|[\s:|-]+\|?$').hasMatch(r)) rows.add(r);
          i++;
        }
        blocks.add(_Table(rows));
        continue;
      }
      final bullet = RegExp(r'^([-*•+])\s+(.*)$').firstMatch(t);
      final number = RegExp(r'^(\d{1,3})[.)]\s+(.*)$').firstMatch(t);
      if (bullet != null || number != null) {
        flushPara();
        final indent = (raw.length - raw.trimLeft().length) >= 2 ? 18.0 : 0.0;
        final mark = bullet != null ? '•' : '${number!.group(1)}.';
        final body = bullet != null ? bullet.group(2)! : number!.group(2)!;
        blocks.add(
          Padding(
            padding: EdgeInsets.only(left: indent, top: 2, bottom: 2),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                SizedBox(
                  width: 22,
                  child: Text(
                    mark,
                    style: TextStyle(
                      fontSize: fontSize,
                      color: AlfredColors.orange,
                    ),
                  ),
                ),
                Expanded(child: _rich(context, body, fontSize)),
              ],
            ),
          ),
        );
        i++;
        continue;
      }
      if (t.startsWith('>')) {
        flushPara();
        final quote = <String>[];
        while (i < lines.length && lines[i].trimLeft().startsWith('>')) {
          quote.add(lines[i].trimLeft().substring(1).trim());
          i++;
        }
        blocks.add(
          Container(
            margin: const EdgeInsets.symmetric(vertical: 4),
            padding: const EdgeInsets.fromLTRB(12, 6, 8, 6),
            decoration: const BoxDecoration(
              border: Border(
                left: BorderSide(color: AlfredColors.orange, width: 3),
              ),
            ),
            child: _rich(
              context,
              quote.join(' '),
              fontSize,
              color: AlfredColors.muted,
            ),
          ),
        );
        continue;
      }
      para.add(t);
      i++;
    }
    flushPara();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        for (final b in blocks)
          Padding(padding: const EdgeInsets.only(bottom: 4), child: b),
      ],
    );
  }
}

final _inline = RegExp(
  r'(`[^`]+`)|(\*\*[^*]+\*\*)|(__[^_]+__)|(\[[^\]]+\]\([^)\s]+\))|(https?://[^\s)\]>]+)|(\*[^*\s][^*]*\*)|(_[^_\s][^_]*_)',
);

Widget _rich(
  BuildContext context,
  String text,
  double size, {
  FontWeight weight = FontWeight.normal,
  Color? color,
}) {
  final base = TextStyle(
    fontSize: size,
    height: 1.45,
    fontWeight: weight,
    color: color ?? Theme.of(context).colorScheme.onSurface,
  );
  final spans = <InlineSpan>[];
  var last = 0;
  for (final m in _inline.allMatches(text)) {
    if (m.start > last)
      spans.add(TextSpan(text: text.substring(last, m.start)));
    final s = m.group(0)!;
    if (m.group(1) != null) {
      spans.add(
        TextSpan(
          text: s.substring(1, s.length - 1),
          style: TextStyle(
            fontFamily: 'Consolas',
            fontFamilyFallback: const ['Menlo', 'monospace'],
            fontSize: size - 1,
            backgroundColor: AlfredColors.orange.withValues(alpha: 0.08),
          ),
        ),
      );
    } else if (m.group(2) != null || m.group(3) != null) {
      spans.add(
        TextSpan(
          text: s.substring(2, s.length - 2),
          style: const TextStyle(fontWeight: FontWeight.w700),
        ),
      );
    } else if (m.group(4) != null) {
      final close = s.indexOf('](');
      final label = s.substring(1, close);
      final url = s.substring(close + 2, s.length - 1);
      spans.add(_link(label, url, base));
    } else if (m.group(5) != null) {
      spans.add(_link(s, s, base));
    } else {
      spans.add(
        TextSpan(
          text: s.substring(1, s.length - 1),
          style: const TextStyle(fontStyle: FontStyle.italic),
        ),
      );
    }
    last = m.end;
  }
  if (last < text.length) spans.add(TextSpan(text: text.substring(last)));
  return Text.rich(TextSpan(style: base, children: spans));
}

InlineSpan _link(String label, String url, TextStyle base) {
  return WidgetSpan(
    alignment: PlaceholderAlignment.baseline,
    baseline: TextBaseline.alphabetic,
    child: MouseRegion(
      cursor: SystemMouseCursors.click,
      child: GestureDetector(
        onTap: () => openLink(url),
        child: Tooltip(
          message: url,
          child: Text(
            label,
            style: base.copyWith(
              color: AlfredColors.orangeDark,
              decoration: TextDecoration.underline,
            ),
          ),
        ),
      ),
    ),
  );
}

class _CodeBlock extends StatelessWidget {
  const _CodeBlock(this.code);
  final String code;

  @override
  Widget build(BuildContext context) {
    final dark = Theme.of(context).brightness == Brightness.dark;
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.symmetric(vertical: 4),
      decoration: BoxDecoration(
        color: dark ? const Color(0xFF0F0E11) : const Color(0xFFF4F1EE),
        borderRadius: BorderRadius.circular(10),
      ),
      child: Stack(
        children: [
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.fromLTRB(12, 10, 44, 10),
            child: Text(
              code,
              style: const TextStyle(
                fontFamily: 'Consolas',
                fontFamilyFallback: ['Menlo', 'monospace'],
                fontSize: 13,
                height: 1.4,
              ),
            ),
          ),
          Positioned(
            right: 4,
            top: 4,
            child: IconButton(
              tooltip: 'Copia',
              iconSize: 16,
              icon: const Icon(Icons.copy_rounded),
              onPressed: () => copyText(context, code, 'Codice copiato'),
            ),
          ),
        ],
      ),
    );
  }
}

class _Table extends StatelessWidget {
  const _Table(this.rows);
  final List<String> rows;

  @override
  Widget build(BuildContext context) {
    final cells = rows
        .map(
          (r) => r
              .replaceAll(RegExp(r'^\||\|$'), '')
              .split('|')
              .map((c) => c.trim())
              .toList(),
        )
        .toList();
    if (cells.isEmpty) return const SizedBox.shrink();
    final cols = cells.map((r) => r.length).reduce((a, b) => a > b ? a : b);
    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: Table(
        defaultColumnWidth: const IntrinsicColumnWidth(),
        border: TableBorder.all(color: Theme.of(context).dividerColor),
        children: [
          for (var r = 0; r < cells.length; r++)
            TableRow(
              decoration: r == 0
                  ? BoxDecoration(
                      color: AlfredColors.orange.withValues(alpha: 0.08),
                    )
                  : null,
              children: [
                for (var c = 0; c < cols; c++)
                  Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 10,
                      vertical: 6,
                    ),
                    child: _rich(
                      context,
                      c < cells[r].length ? cells[r][c] : '',
                      13.5,
                      weight: r == 0 ? FontWeight.w600 : FontWeight.normal,
                    ),
                  ),
              ],
            ),
        ],
      ),
    );
  }
}

import 'package:flutter/material.dart';

import '../../core/util.dart';
import '../../state/alfred_state.dart';
import '../widgets/cards.dart';
import '../widgets/common.dart';

/// Resoconti mensili di nutrizionista, personal trainer e tutor.
class ReportsScreen extends StatefulWidget {
  const ReportsScreen({super.key, required this.st});
  final AlfredState st;

  @override
  State<ReportsScreen> createState() => _ReportsScreenState();
}

class _ReportsScreenState extends State<ReportsScreen> {
  String? _month;

  @override
  Widget build(BuildContext context) {
    final st = widget.st;
    return ListenableBuilder(
      listenable: st,
      builder: (context, _) {
        final list = st.reports?.objs('reports') ?? <Json>[];
        final sel =
            list.where((r) => r.s('month') == _month).firstOrNull ??
            list.firstOrNull;
        return AppPage(
          title: 'Resoconti',
          subtitle:
              'Com\'è andato il mese: alimentazione, allenamento e studio',
          actions: [
            FilledButton.icon(
              icon: const Icon(Icons.auto_awesome_outlined, size: 18),
              label: const Text('Prepara il resoconto del mese scorso'),
              onPressed: () {
                st.generateReport();
                st.toast('Ci lavoro: arriva in chat tra qualche secondo');
              },
            ),
          ],
          child: list.isEmpty
              ? const EmptyState(
                  icon: Icons.insights_outlined,
                  text:
                      'Ancora nessun resoconto. Alfred lo prepara da solo all\'inizio di ogni mese, '
                      'oppure chiedilo adesso.',
                )
              : Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    SizedBox(
                      width: 240,
                      child: ListView(
                        padding: const EdgeInsets.all(16),
                        children: [
                          for (final r in list)
                            ListTile(
                              selected: identical(r, sel),
                              shape: RoundedRectangleBorder(
                                borderRadius: BorderRadius.circular(10),
                              ),
                              title: Text(capitalize(monthName(r.s('month')))),
                              subtitle: Text(dateMs(r.i('created'))),
                              onTap: () =>
                                  setState(() => _month = r.s('month')),
                            ),
                        ],
                      ),
                    ),
                    const VerticalDivider(width: 1),
                    Expanded(
                      child: sel == null
                          ? const SizedBox.shrink()
                          : SelectionArea(
                              child: ListView(
                                padding: const EdgeInsets.all(24),
                                children: [
                                  Text(
                                    sel.s('title'),
                                    style: Theme.of(context)
                                        .textTheme
                                        .titleLarge,
                                  ),
                                  const SizedBox(height: 14),
                                  ReportView(sel),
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

import 'package:flutter/material.dart';

import '../../core/util.dart';
import '../../state/alfred_state.dart';
import '../theme.dart';
import '../widgets/cards.dart';
import '../widgets/common.dart';

/// Ricettario di famiglia: le ricette salvate con ⭐ e quelle proposte di recente in chat.
class RecipesScreen extends StatelessWidget {
  const RecipesScreen({super.key, required this.st});
  final AlfredState st;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: st,
      builder: (context, _) {
        final r = st.recipes;
        final saved = r?.objs('saved') ?? <Json>[];
        final recent = r?.objs('recent') ?? <Json>[];
        return AppPage(
          title: 'Ricette',
          subtitle: 'Il ricettario di famiglia',
          actions: [
            IconButton(
              tooltip: 'Aggiorna',
              icon: const Icon(Icons.refresh_rounded),
              onPressed: () => st.request('recipes.request'),
            ),
          ],
          child: r == null
              ? const EmptyState(
                  icon: Icons.menu_book_outlined,
                  text: 'Carico il ricettario…',
                )
              : (saved.isEmpty && recent.isEmpty)
              ? const EmptyState(
                  icon: Icons.menu_book_outlined,
                  text:
                      'Nessuna ricetta. Chiedi al cuoco in chat ("cosa cucino stasera con zucchine e uova?") '
                      'e salva quelle che ti piacciono.',
                )
              : ListView(
                  padding: const EdgeInsets.all(24),
                  children: [
                    if (saved.isNotEmpty) ...[
                      const _Header('Salvate'),
                      _grid(context, saved, saved: true),
                    ],
                    if (recent.isNotEmpty) ...[
                      _Header(
                        'Proposte negli ultimi ${r.i('recentDays', 7)} giorni',
                      ),
                      _grid(context, recent, saved: false),
                    ],
                  ],
                ),
        );
      },
    );
  }

  Widget _grid(BuildContext context, List<Json> list, {required bool saved}) {
    return Wrap(
      spacing: 14,
      runSpacing: 14,
      children: [
        for (final r in list)
          SizedBox(
            width: 300,
            child: Card(
              child: InkWell(
                borderRadius: BorderRadius.circular(14),
                onTap: () => showRecipeDialog(context, st, r),
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Expanded(
                            child: Text(
                              r.s('title'),
                              style: const TextStyle(
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                          ),
                          if (r.b('saved'))
                            const Icon(
                              Icons.star_rounded,
                              color: AlfredColors.warning,
                              size: 18,
                            ),
                        ],
                      ),
                      const SizedBox(height: 4),
                      Text(
                        [
                          if (r.iN('minutes') != null) '${r.i('minutes')} min',
                          if (r.iN('kcal') != null) '${r.i('kcal')} kcal',
                          '${r.objs('ingredients').length} ingredienti',
                          if (r.sn('savedBy') != null)
                            'salvata da ${r.s('savedBy')}',
                        ].join(' · '),
                        style: const TextStyle(
                          fontSize: 12.5,
                          color: AlfredColors.muted,
                        ),
                      ),
                      const SizedBox(height: 8),
                      Row(
                        children: [
                          if (r.iN('id') != null) ...[
                            IconButton(
                              tooltip: r.b('saved')
                                  ? 'Togli dalle salvate'
                                  : 'Salva',
                              icon: Icon(
                                r.b('saved')
                                    ? Icons.star_rounded
                                    : Icons.star_outline_rounded,
                                color: AlfredColors.warning,
                                size: 20,
                              ),
                              onPressed: () => st.recipeOp(
                                r.b('saved') ? 'unsave' : 'save',
                                r.i('id'),
                              ),
                            ),
                            IconButton(
                              tooltip: 'Ingredienti nella lista della spesa',
                              icon: const Icon(
                                Icons.add_shopping_cart_rounded,
                                size: 20,
                              ),
                              onPressed: () {
                                st.recipeOp('to_shopping', r.i('id'));
                                st.toast(
                                  'Ingredienti aggiunti alla lista della spesa',
                                );
                              },
                            ),
                            IconButton(
                              tooltip: 'Elimina',
                              icon: const Icon(
                                Icons.delete_outline_rounded,
                                size: 20,
                              ),
                              onPressed: () async {
                                if (await confirm(
                                  context,
                                  'Eliminare la ricetta?',
                                  r.s('title'),
                                )) {
                                  st.recipeOp('delete', r.i('id'));
                                }
                              },
                            ),
                          ],
                        ],
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
      ],
    );
  }
}

class _Header extends StatelessWidget {
  const _Header(this.text);
  final String text;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 8, bottom: 10),
    child: Text(
      text,
      style: Theme.of(context).textTheme.titleMedium
          ?.copyWith(fontWeight: FontWeight.w600),
    ),
  );
}

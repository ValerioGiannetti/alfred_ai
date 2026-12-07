import 'package:flutter/material.dart';

import '../../core/util.dart';
import '../../net/protocol.dart';
import '../../state/alfred_state.dart';
import '../theme.dart';
import '../widgets/common.dart';

/// Lista della spesa e dispensa, condivise con la famiglia.
class ShoppingScreen extends StatelessWidget {
  const ShoppingScreen({super.key, required this.st});
  final AlfredState st;

  @override
  Widget build(BuildContext context) {
    return DefaultTabController(
      length: 2,
      child: AppPage(
        title: 'Spesa e dispensa',
        subtitle:
            'Condivise con la famiglia: si aggiornano su tutti i dispositivi',
        child: Column(
          children: [
            const TabBar(
              tabs: [
                Tab(text: 'Lista della spesa'),
                Tab(text: 'Dispensa'),
              ],
            ),
            Expanded(
              child: TabBarView(
                children: [
                  _ShoppingList(st: st),
                  _Pantry(st: st),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

String _qty(Json it) {
  final q = it.dN('qty');
  if (q == null) return '';
  final n = q == q.roundToDouble()
      ? q.toInt().toString()
      : q.toString().replaceAll('.', ',');
  return '$n ${it.s('unit')}'.trim();
}

Map<String, List<Json>> _byCategory(List<Json> items) {
  final out = <String, List<Json>>{};
  for (final it in items) {
    out.putIfAbsent(it.s('category', 'Altro'), () => []).add(it);
  }
  return out;
}

class _ShoppingList extends StatefulWidget {
  const _ShoppingList({required this.st});
  final AlfredState st;

  @override
  State<_ShoppingList> createState() => _ShoppingListState();
}

class _ShoppingListState extends State<_ShoppingList> {
  final _add = TextEditingController();

  @override
  void dispose() {
    _add.dispose();
    super.dispose();
  }

  void _addItem() {
    final t = _add.text.trim();
    if (t.isEmpty) return;
    widget.st.shoppingUpdate({'op': 'add', 'name': t});
    _add.clear();
  }

  @override
  Widget build(BuildContext context) {
    final st = widget.st;
    return ListenableBuilder(
      listenable: st,
      builder: (context, _) {
        final items = st.shopping;
        final checked = items?.where((i) => i.b('checked')).length ?? 0;
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(24, 16, 24, 8),
              child: Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _add,
                      decoration: const InputDecoration(
                        hintText: 'Aggiungi (es. "2 kg di mele", "latte")',
                        prefixIcon: Icon(Icons.add_shopping_cart_rounded),
                      ),
                      onSubmitted: (_) => _addItem(),
                    ),
                  ),
                  const SizedBox(width: 10),
                  FilledButton(
                    onPressed: _addItem,
                    child: const Text('Aggiungi'),
                  ),
                  const SizedBox(width: 10),
                  OutlinedButton.icon(
                    icon: const Icon(Icons.restaurant_rounded, size: 18),
                    label: const Text('Dal programma'),
                    onPressed: () =>
                        st.shoppingUpdate({'op': 'from_plan', 'days': 7}),
                  ),
                ],
              ),
            ),
            if (st.loading.contains(Domain.shopping))
              const LinearProgressIndicator(minHeight: 2),
            Expanded(
              child: items == null
                  ? const EmptyState(
                      icon: Icons.shopping_cart_outlined,
                      text: 'Carico la lista…',
                    )
                  : items.isEmpty
                  ? const EmptyState(
                      icon: Icons.shopping_cart_outlined,
                      text:
                          'La lista è vuota. Aggiungi qui, chiedi ad Alfred ("metti in lista il pane") '
                          'o prendi la spesa dal programma alimentare.',
                    )
                  : ListView(
                      padding: const EdgeInsets.fromLTRB(24, 8, 24, 24),
                      children: [
                        for (final e in _byCategory(items).entries) ...[
                          Padding(
                            padding: const EdgeInsets.only(top: 12, bottom: 4),
                            child: Text(
                              e.key.toUpperCase(),
                              style: const TextStyle(
                                fontSize: 12,
                                color: AlfredColors.muted,
                                letterSpacing: 0.6,
                              ),
                            ),
                          ),
                          for (final it in e.value)
                            CheckboxListTile(
                              value: it.b('checked'),
                              controlAffinity: ListTileControlAffinity.leading,
                              dense: true,
                              onChanged: (_) => st.shoppingUpdate({
                                'op': it.b('checked') ? 'uncheck' : 'check',
                                'id': it.i('id'),
                              }),
                              title: Text(
                                it.s('label').isNotEmpty
                                    ? it.s('label')
                                    : it.s('name'),
                                style: TextStyle(
                                  decoration: it.b('checked')
                                      ? TextDecoration.lineThrough
                                      : null,
                                  color: it.b('checked')
                                      ? AlfredColors.muted
                                      : null,
                                ),
                              ),
                              subtitle:
                                  _qty(it).isEmpty && it.sn('source') == null
                                  ? null
                                  : Text(
                                      [
                                        _qty(it),
                                        if (it.sn('source') != null)
                                          'da ${it.s('source')}',
                                      ].where((x) => x.isNotEmpty).join(' · '),
                                    ),
                              secondary: IconButton(
                                tooltip: 'Togli',
                                icon: const Icon(Icons.close_rounded, size: 18),
                                onPressed: () => st.shoppingUpdate({
                                  'op': 'remove',
                                  'id': it.i('id'),
                                }),
                              ),
                            ),
                        ],
                      ],
                    ),
            ),
            if (checked > 0)
              Padding(
                padding: const EdgeInsets.fromLTRB(24, 0, 24, 16),
                child: Row(
                  children: [
                    Text(
                      '$checked presi',
                      style: const TextStyle(color: AlfredColors.muted),
                    ),
                    const Spacer(),
                    TextButton(
                      onPressed: () =>
                          st.shoppingUpdate({'op': 'clear_checked'}),
                      child: const Text('Togli i presi'),
                    ),
                    const SizedBox(width: 8),
                    FilledButton.icon(
                      icon: const Icon(Icons.kitchen_outlined, size: 18),
                      label: const Text('Spesa fatta: metti in dispensa'),
                      onPressed: () => st.shoppingUpdate({'op': 'done'}),
                    ),
                  ],
                ),
              ),
          ],
        );
      },
    );
  }
}

class _Pantry extends StatelessWidget {
  const _Pantry({required this.st});
  final AlfredState st;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: st,
      builder: (context, _) {
        final items = st.pantry;
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(24, 16, 24, 8),
              child: Row(
                children: [
                  const Expanded(
                    child: Text(
                      'I codici a barre si leggono con il telefono; qui puoi aggiungere a mano, '
                      'segnare cosa finisce e correggere le scadenze.',
                      style: TextStyle(color: AlfredColors.muted),
                    ),
                  ),
                  FilledButton.icon(
                    icon: const Icon(Icons.add_rounded, size: 18),
                    label: const Text('Aggiungi'),
                    onPressed: () => _add(context),
                  ),
                ],
              ),
            ),
            Expanded(
              child: items == null
                  ? const EmptyState(
                      icon: Icons.kitchen_outlined,
                      text: 'Carico la dispensa…',
                    )
                  : items.isEmpty
                  ? const EmptyState(
                      icon: Icons.kitchen_outlined,
                      text: 'La dispensa è vuota.',
                    )
                  : ListView(
                      padding: const EdgeInsets.fromLTRB(24, 8, 24, 24),
                      children: [
                        for (final e in _byCategory(items).entries) ...[
                          Padding(
                            padding: const EdgeInsets.only(top: 12, bottom: 4),
                            child: Text(
                              e.key.toUpperCase(),
                              style: const TextStyle(
                                fontSize: 12,
                                color: AlfredColors.muted,
                                letterSpacing: 0.6,
                              ),
                            ),
                          ),
                          for (final it in e.value) _pantryRow(context, it),
                        ],
                      ],
                    ),
            ),
          ],
        );
      },
    );
  }

  Widget _pantryRow(BuildContext context, Json it) {
    final exp = parseDay(it.sn('expires'));
    final today = DateTime.now();
    final days = exp
        ?.difference(DateTime(today.year, today.month, today.day))
        .inDays;
    final color = days == null
        ? AlfredColors.muted
        : days < 0
        ? AlfredColors.danger
        : days <= 3
        ? AlfredColors.warning
        : AlfredColors.online;
    final expText = days == null
        ? 'senza scadenza'
        : days < 0
        ? 'scaduto il ${isoDay(it.s('expires'))}'
        : days == 0
        ? 'scade oggi'
        : 'scade ${isoDay(it.s('expires'))}${it.b('estimated') ? ' (stima)' : ''}';
    return ListTile(
      dense: true,
      title: Text(it.s('label').isNotEmpty ? it.s('label') : it.s('name')),
      subtitle: Text(
        [_qty(it), expText].where((x) => x.isNotEmpty).join(' · '),
        style: TextStyle(color: color),
      ),
      trailing: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          IconButton(
            tooltip: 'Cambia scadenza',
            icon: const Icon(Icons.event_outlined, size: 18),
            onPressed: () async {
              final d = await showDatePicker(
                context: context,
                initialDate: exp ?? today,
                firstDate: today.subtract(const Duration(days: 365)),
                lastDate: today.add(const Duration(days: 3650)),
              );
              if (d != null)
                st.pantryUpdate({
                  'op': 'set_expiry',
                  'id': it.i('id'),
                  'expires': isoDate(d),
                });
            },
          ),
          IconButton(
            tooltip: 'Consumato',
            icon: const Icon(Icons.remove_circle_outline_rounded, size: 18),
            onPressed: () =>
                st.pantryUpdate({'op': 'consume', 'id': it.i('id')}),
          ),
          IconButton(
            tooltip: 'Elimina',
            icon: const Icon(Icons.delete_outline_rounded, size: 18),
            onPressed: () =>
                st.pantryUpdate({'op': 'remove', 'id': it.i('id')}),
          ),
        ],
      ),
    );
  }

  Future<void> _add(BuildContext context) async {
    final name = TextEditingController();
    final qty = TextEditingController();
    final unit = TextEditingController();
    DateTime? exp;
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, set) => AlertDialog(
          title: const Text('Aggiungi alla dispensa'),
          content: SizedBox(
            width: 400,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(
                  controller: name,
                  autofocus: true,
                  decoration: const InputDecoration(labelText: 'Prodotto'),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: qty,
                        decoration: const InputDecoration(
                          labelText: 'Quantità',
                        ),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: TextField(
                        controller: unit,
                        decoration: const InputDecoration(
                          labelText: 'Unità (g, kg, pz…)',
                        ),
                      ),
                    ),
                  ],
                ),
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.event_outlined),
                  title: Text(
                    exp == null
                        ? 'Scadenza: stimata dal tipo di prodotto'
                        : 'Scadenza: ${isoDay(isoDate(exp!))}',
                  ),
                  onTap: () async {
                    final now = DateTime.now();
                    final d = await showDatePicker(
                      context: c,
                      initialDate: now,
                      firstDate: now.subtract(const Duration(days: 30)),
                      lastDate: now.add(const Duration(days: 3650)),
                    );
                    if (d != null) set(() => exp = d);
                  },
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
              child: const Text('Aggiungi'),
            ),
          ],
        ),
      ),
    );
    if (ok == true && name.text.trim().isNotEmpty) {
      st.pantryUpdate({
        'op': 'add',
        'name': name.text.trim(),
        'qty': double.tryParse(qty.text.replaceAll(',', '.')),
        'unit': unit.text.trim().isEmpty ? null : unit.text.trim(),
        'expires': exp == null ? null : isoDate(exp!),
      });
    }
    name.dispose();
    qty.dispose();
    unit.dispose();
  }
}

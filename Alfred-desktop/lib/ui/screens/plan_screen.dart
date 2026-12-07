import 'package:flutter/material.dart';

import '../../core/util.dart';
import '../../net/protocol.dart';
import '../../state/alfred_state.dart';
import '../theme.dart';
import '../widgets/cards.dart';
import '../widgets/common.dart';
import '../widgets/markdown.dart';

const _dayNames = {
  'MON': 'Lunedì',
  'TUE': 'Martedì',
  'WED': 'Mercoledì',
  'THU': 'Giovedì',
  'FRI': 'Venerdì',
  'SAT': 'Sabato',
  'SUN': 'Domenica',
};
const _dayOrder = ['MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT', 'SUN'];
const _itDays = [
  'lunedì',
  'martedì',
  'mercoledì',
  'giovedì',
  'venerdì',
  'sabato',
  'domenica',
];

/// Indice 0..6 (lunedì = 0) del giorno del programma, -1 se sconosciuto.
int _dayIndex(String day) {
  final up = day.trim().toUpperCase();
  final i = _dayOrder.indexWhere((d) => up.startsWith(d));
  if (i >= 0) return i;
  final low = day.trim().toLowerCase();
  return _itDays.indexWhere((d) => low.startsWith(d.substring(0, 3)));
}

String _dayLabel(String day) {
  final i = _dayIndex(day);
  return i >= 0 ? _dayNames[_dayOrder[i]]! : capitalize(day);
}

/// Programma del Nutrizionista o del Personal Trainer, con la scheda del corpo (peso, BMI, fabbisogno).
class PlanScreen extends StatefulWidget {
  const PlanScreen({super.key, required this.st, required this.domain});
  final AlfredState st;
  final String domain;

  @override
  State<PlanScreen> createState() => _PlanScreenState();
}

class _PlanScreenState extends State<PlanScreen> {
  int? _day;

  AlfredState get st => widget.st;
  bool get nutrition => widget.domain == Domain.nutrition;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: st,
      builder: (context, _) {
        final proposal = st.proposals[widget.domain];
        final plan = st.plans[widget.domain];
        final loading = st.loading.contains(widget.domain);
        return AppPage(
          title: Domain.label(widget.domain),
          subtitle: nutrition
              ? 'Il programma alimentare della settimana'
              : 'Il programma di allenamento della settimana',
          actions: [
            if (loading)
              const SizedBox(
                width: 20,
                height: 20,
                child: CircularProgressIndicator(strokeWidth: 2),
              ),
            if (plan != null) ...[
              OutlinedButton.icon(
                icon: const Icon(Icons.refresh_rounded, size: 18),
                label: const Text('Nuova proposta'),
                onPressed: () =>
                    st.requestPlan(widget.domain, regenerate: true),
              ),
              IconButton(
                tooltip: 'Elimina programma',
                icon: const Icon(Icons.delete_outline_rounded),
                onPressed: () async {
                  if (await confirm(
                    context,
                    'Eliminare il programma?',
                    'Sparisce qui e sul telefono, con i suoi promemoria. Lo storico resta.',
                  )) {
                    st.deletePlan(widget.domain);
                  }
                },
              ),
            ],
          ],
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: ListView(
                  padding: const EdgeInsets.all(24),
                  children: [
                    if (proposal != null) _proposalBanner(proposal),
                    if (plan != null)
                      _planView(plan)
                    else if (proposal == null)
                      SizedBox(
                        height: 380,
                        child: EmptyState(
                          icon: nutrition
                              ? Icons.restaurant_rounded
                              : Icons.fitness_center_rounded,
                          text: loading
                              ? 'Carico il programma…'
                              : 'Nessun programma attivo. Chiedilo in chat (es. "preparami un programma '
                                    '${nutrition ? 'alimentare per dimagrire' : 'di allenamento a casa, 3 volte a settimana'}") '
                                    'oppure fattelo proporre adesso.',
                          action: loading
                              ? null
                              : FilledButton(
                                  onPressed: () => st.requestPlan(
                                    widget.domain,
                                    regenerate: true,
                                  ),
                                  child: const Text('Proponimi un programma'),
                                ),
                        ),
                      ),
                  ],
                ),
              ),
              SizedBox(
                width: 340,
                child: ListView(
                  padding: const EdgeInsets.fromLTRB(0, 24, 24, 24),
                  children: [_BodyPanel(st: st)],
                ),
              ),
            ],
          ),
        );
      },
    );
  }

  Widget _proposalBanner(Json p) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 20),
      child: Card(
        color: AlfredColors.orangeSoft,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Icon(
                    Icons.new_releases_outlined,
                    color: AlfredColors.orange,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      'Nuova proposta: ${p.s('title', 'programma')}',
                      style: const TextStyle(
                        fontWeight: FontWeight.w700,
                        color: Colors.black87,
                      ),
                    ),
                  ),
                ],
              ),
              if (p.sn('notes') != null)
                Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: Text(
                    p.s('notes'),
                    style: const TextStyle(color: Colors.black87),
                  ),
                ),
              const SizedBox(height: 6),
              Text(
                '${p.objs('days').length} giorni${p.sn('startDate') != null ? ' · dal ${isoDay(p.s('startDate'))}' : ''}. '
                'Confermando, i promemoria li programma il telefono.',
                style: const TextStyle(color: Colors.black54, fontSize: 12.5),
              ),
              const SizedBox(height: 10),
              Row(
                children: [
                  FilledButton(
                    onPressed: () => st.confirmPlan(widget.domain),
                    child: const Text('Avvia programma'),
                  ),
                  const SizedBox(width: 8),
                  TextButton(
                    onPressed: () => st.rejectPlan(widget.domain),
                    child: const Text('Rifiuta'),
                  ),
                  const SizedBox(width: 8),
                  TextButton(
                    onPressed: () => _preview(p),
                    child: const Text('Guarda i giorni'),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  void _preview(Json p) {
    showDialog(
      context: context,
      builder: (c) => AlertDialog(
        title: Text(p.s('title', 'Proposta')),
        content: SizedBox(
          width: 640,
          height: 520,
          child: SingleChildScrollView(child: _days(p, all: true)),
        ),
        actions: [
          FilledButton(
            onPressed: () => Navigator.pop(c),
            child: const Text('Chiudi'),
          ),
        ],
      ),
    );
  }

  Widget _planView(Json plan) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          plan.s('title', 'Programma attivo'),
          style: Theme.of(context).textTheme.titleLarge,
        ),
        if (plan.sn('startDate') != null)
          Text(
            'In vigore dal ${isoDay(plan.s('startDate'))}',
            style: const TextStyle(color: AlfredColors.muted),
          ),
        if (plan.sn('notes') != null) ...[
          const SizedBox(height: 8),
          MarkdownView(plan.s('notes')),
        ],
        const SizedBox(height: 14),
        _days(plan),
      ],
    );
  }

  Widget _days(Json plan, {bool all = false}) {
    final days = plan.objs('days');
    if (days.isEmpty) return const Text('Programma senza giorni.');
    if (all) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final d in days) ...[
            Padding(
              padding: const EdgeInsets.only(top: 10, bottom: 4),
              child: Text(
                _dayLabel(d.s('day')),
                style: const TextStyle(fontWeight: FontWeight.w700),
              ),
            ),
            ...d.objs('items').map((it) => _item(it, compact: true)),
          ],
        ],
      );
    }
    final today = DateTime.now().weekday - 1;
    final todayIdx = days.indexWhere((d) => _dayIndex(d.s('day')) == today);
    final sel = (_day ?? (todayIdx >= 0 ? todayIdx : 0)).clamp(
      0,
      days.length - 1,
    );
    final d = days[sel];
    final kcal = d
        .objs('items')
        .map((it) => it.iN('kcal') ?? _kcal(it.sn('tag')) ?? 0)
        .fold<int>(0, (a, b) => a + b);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          spacing: 6,
          runSpacing: 6,
          children: [
            for (var i = 0; i < days.length; i++)
              ChoiceChip(
                label: Text(
                  _dayLabel(days[i].s('day')) +
                      (i == todayIdx ? ' · oggi' : ''),
                ),
                selected: i == sel,
                onSelected: (_) => setState(() => _day = i),
              ),
          ],
        ),
        const SizedBox(height: 14),
        Panel(
          title: d.sn('title') ?? _dayLabel(d.s('day')),
          trailing: kcal > 0 ? Pill('$kcal kcal') : null,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (d.sn('summary') != null)
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: Text(
                    d.s('summary'),
                    style: const TextStyle(color: AlfredColors.muted),
                  ),
                ),
              for (final it in d.objs('items')) _item(it),
            ],
          ),
        ),
      ],
    );
  }

  static int? _kcal(String? tag) {
    if (tag == null) return null;
    final m = RegExp(r'(\d{2,4})\s*kcal', caseSensitive: false).firstMatch(tag);
    return m == null ? null : int.tryParse(m.group(1)!);
  }

  Widget _item(Json it, {bool compact = false}) {
    return Padding(
      padding: EdgeInsets.symmetric(vertical: compact ? 3 : 8),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 52,
            child: Text(
              it.s('time'),
              style: const TextStyle(
                color: AlfredColors.orange,
                fontWeight: FontWeight.w600,
              ),
            ),
          ),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  it.s('title'),
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                if (it.sn('detail') != null)
                  Text(
                    it.s('detail'),
                    style: const TextStyle(
                      color: AlfredColors.muted,
                      height: 1.35,
                    ),
                  ),
              ],
            ),
          ),
          if (it.sn('tag') != null)
            Padding(
              padding: const EdgeInsets.only(left: 8),
              child: Pill(it.s('tag')),
            ),
          if (!compact)
            Padding(
              padding: const EdgeInsets.only(left: 6),
              child: TextButton(
                onPressed: () {
                  if (nutrition) {
                    st.requestRecipe(it);
                  } else {
                    st.requestExercise(it);
                  }
                  showFetchDialog(context, st, recipe: nutrition);
                },
                child: const Text('Come si fa?'),
              ),
            ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------- peso, altezza, BMI e fabbisogno
const _activity = {
  'sedentario': 'Sedentaria',
  'leggero': 'Leggera',
  'moderato': 'Moderata',
  'intenso': 'Intensa',
  'molto_intenso': 'Molto intensa',
};
const _goals = {
  'dimagrimento': 'Dimagrire',
  'mantenimento': 'Mantenere',
  'ipertrofia': 'Massa muscolare',
};

class _BodyPanel extends StatelessWidget {
  const _BodyPanel({required this.st});
  final AlfredState st;

  @override
  Widget build(BuildContext context) {
    final b = st.body;
    if (b == null) {
      return const Panel(
        title: 'Il tuo corpo',
        child: Text(
          'Carico i dati…',
          style: TextStyle(color: AlfredColors.muted),
        ),
      );
    }
    final need = b.objN('need');
    final bandColor = switch (b.s('band')) {
      'normal' => AlfredColors.online,
      'over' => AlfredColors.warning,
      'obese' || 'under' => AlfredColors.danger,
      _ => AlfredColors.muted,
    };
    return Panel(
      title: 'Il tuo corpo',
      trailing: IconButton(
        tooltip: 'Modifica',
        icon: const Icon(Icons.edit_outlined, size: 18),
        onPressed: () => _edit(context, b),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          InfoRow(
            'Peso',
            b.dN('weightKg') != null
                ? '${b.dN('weightKg')!.toStringAsFixed(1)} kg'
                : '—',
          ),
          InfoRow(
            'Altezza',
            b.iN('heightCm') != null ? '${b.i('heightCm')} cm' : '—',
          ),
          InfoRow('Età', b.iN('age') != null ? '${b.i('age')} anni' : '—'),
          InfoRow('Attività', _activity[b.s('activityLevel')] ?? '—'),
          InfoRow('Obiettivo', _goals[b.s('goal')] ?? '—'),
          if (b.dN('bmi') != null) ...[
            const SizedBox(height: 10),
            Row(
              children: [
                Text(
                  'BMI ${b.dN('bmi')!.toStringAsFixed(1)}',
                  style: const TextStyle(
                    fontSize: 20,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(width: 10),
                if (b.sn('category') != null)
                  Pill(b.s('category'), color: bandColor),
              ],
            ),
            if (b.dN('healthyMinKg') != null)
              Text(
                'Peso sano per la tua altezza: ${b.dN('healthyMinKg')!.toStringAsFixed(0)}–'
                '${b.dN('healthyMaxKg')?.toStringAsFixed(0) ?? '?'} kg',
                style: const TextStyle(
                  color: AlfredColors.muted,
                  fontSize: 12.5,
                ),
              ),
          ],
          if (need != null) ...[
            const Divider(height: 24),
            Text(
              '${need.i('targetKcal')} kcal al giorno',
              style: const TextStyle(
                fontSize: 18,
                fontWeight: FontWeight.w700,
                color: AlfredColors.orange,
              ),
            ),
            Text(
              'Proteine ${need.i('proteinG')} g · Carboidrati ${need.i('carbsG')} g · Grassi ${need.i('fatG')} g',
              style: const TextStyle(fontSize: 12.5),
            ),
            Text(
              'Metabolismo ${need.i('bmr')} kcal · consumo ${need.i('tdee')} kcal',
              style: const TextStyle(fontSize: 12, color: AlfredColors.muted),
            ),
          ],
          if (b.strs('needMissing').isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(
                'Per un calcolo preciso manca: ${b.strs('needMissing').join(', ')}',
                style: const TextStyle(
                  fontSize: 12,
                  color: AlfredColors.warning,
                ),
              ),
            ),
          if (b.s('note').isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(
                b.s('note'),
                style: const TextStyle(fontSize: 12, color: AlfredColors.muted),
              ),
            ),
          if (b.objs('history').length > 1) ...[
            const Divider(height: 24),
            const Text(
              'Ultime pesate',
              style: TextStyle(fontWeight: FontWeight.w600),
            ),
            for (final w in b.objs('history').reversed.take(6))
              InfoRow(
                isoDay(w.s('date')),
                '${w.dN('weightKg')?.toStringAsFixed(1) ?? '?'} kg',
              ),
          ],
        ],
      ),
    );
  }

  Future<void> _edit(BuildContext context, Json b) async {
    final w = TextEditingController(
      text: b.dN('weightKg')?.toStringAsFixed(1) ?? '',
    );
    final h = TextEditingController(text: b.iN('heightCm')?.toString() ?? '');
    final a = TextEditingController(text: b.iN('age')?.toString() ?? '');
    String? sex = b.sn('sex');
    String? act = b.sn('activityLevel');
    String? goal = b.sn('goal');
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, set) => AlertDialog(
          title: const Text('Il tuo corpo'),
          content: SizedBox(
            width: 420,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: w,
                        decoration: const InputDecoration(
                          labelText: 'Peso (kg)',
                        ),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: TextField(
                        controller: h,
                        decoration: const InputDecoration(
                          labelText: 'Altezza (cm)',
                        ),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: TextField(
                        controller: a,
                        decoration: const InputDecoration(labelText: 'Età'),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 14),
                const Text('Sesso'),
                Wrap(
                  spacing: 6,
                  children: [
                    for (final e in const {'M': 'Uomo', 'F': 'Donna'}.entries)
                      ChoiceChip(
                        label: Text(e.value),
                        selected: sex == e.key,
                        onSelected: (_) => set(() => sex = e.key),
                      ),
                  ],
                ),
                const SizedBox(height: 10),
                const Text('Attività'),
                Wrap(
                  spacing: 6,
                  runSpacing: 4,
                  children: [
                    for (final e in _activity.entries)
                      ChoiceChip(
                        label: Text(e.value),
                        selected: act == e.key,
                        onSelected: (_) => set(() => act = e.key),
                      ),
                  ],
                ),
                const SizedBox(height: 10),
                const Text('Obiettivo'),
                Wrap(
                  spacing: 6,
                  children: [
                    for (final e in _goals.entries)
                      ChoiceChip(
                        label: Text(e.value),
                        selected: goal == e.key,
                        onSelected: (_) => set(() => goal = e.key),
                      ),
                  ],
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
              child: const Text('Salva'),
            ),
          ],
        ),
      ),
    );
    if (ok == true) {
      st.updateBody({
        'weightKg': double.tryParse(w.text.replaceAll(',', '.')),
        'heightCm': int.tryParse(h.text.trim()),
        'age': int.tryParse(a.text.trim()),
        'sex': sex,
        'activityLevel': act,
        'goal': goal,
      });
    }
    w.dispose();
    h.dispose();
    a.dispose();
  }
}

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../core/util.dart';
import '../../net/socket.dart';
import '../../state/alfred_state.dart';
import '../theme.dart';
import '../widgets/cards.dart';
import '../widgets/common.dart';
import '../widgets/markdown.dart';

/// Chat con Alfred: Invio manda, Maiusc+Invio va a capo.
class ChatScreen extends StatefulWidget {
  const ChatScreen({super.key, required this.st, required this.openResearch});
  final AlfredState st;
  final void Function(int id) openResearch;

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  final _input = TextEditingController();
  final _focus = FocusNode();

  AlfredState get st => widget.st;

  @override
  void dispose() {
    _input.dispose();
    _focus.dispose();
    super.dispose();
  }

  void _send() {
    final t = _input.text.trim();
    if (t.isEmpty) return;
    st.sendChat(t);
    _input.clear();
    _focus.requestFocus();
  }

  @override
  Widget build(BuildContext context) {
    return AppPage(
      title: 'Chat',
      subtitle: 'Scrivi ad Alfred: smista lui la richiesta all\'esperto giusto',
      actions: [
        OutlinedButton.icon(
          icon: const Icon(Icons.add_comment_outlined, size: 18),
          label: const Text('Nuova conversazione'),
          onPressed: () async {
            if (await confirm(
              context,
              'Nuova conversazione?',
              'La chat si svuota qui e sul telefono. Profilo, ricordi e programmi restano.',
              ok: 'Svuota',
            )) {
              st.clearChat();
            }
          },
        ),
      ],
      child: ListenableBuilder(
        listenable: st,
        builder: (context, _) {
          final msgs = st.messages.reversed.toList();
          return Column(
            children: [
              Expanded(
                child: msgs.isEmpty
                    ? const EmptyState(
                        icon: Icons.forum_outlined,
                        text:
                            'Nessun messaggio oggi. Chiedi qualcosa ad Alfred: un piano per la settimana, '
                            'una ricetta, un progetto da costruire, una ricerca approfondita…',
                      )
                    : SelectionArea(
                        child: ListView.builder(
                          reverse: true,
                          padding: const EdgeInsets.fromLTRB(24, 12, 24, 12),
                          itemCount: msgs.length + 1,
                          itemBuilder: (context, i) {
                            if (i == msgs.length) {
                              return st.hasOlder
                                  ? Center(
                                      child: TextButton(
                                        onPressed: st.loadOlder,
                                        child: const Text(
                                          'Mostra messaggi precedenti',
                                        ),
                                      ),
                                    )
                                  : const SizedBox(height: 8);
                            }
                            return _Bubble(
                              m: msgs[i],
                              st: st,
                              openResearch: widget.openResearch,
                            );
                          },
                        ),
                      ),
              ),
              if (st.typing != null)
                Padding(
                  padding: const EdgeInsets.only(left: 28, bottom: 4),
                  child: Row(
                    children: [
                      const SizedBox(
                        width: 12,
                        height: 12,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      ),
                      const SizedBox(width: 8),
                      Text(
                        '${capitalize(st.typing!)} sta scrivendo…',
                        style: const TextStyle(
                          color: AlfredColors.muted,
                          fontStyle: FontStyle.italic,
                        ),
                      ),
                    ],
                  ),
                ),
              _composer(),
            ],
          );
        },
      ),
    );
  }

  Widget _composer() {
    final offline = st.conn != Conn.connected;
    return Container(
      padding: const EdgeInsets.fromLTRB(20, 10, 20, 16),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          Expanded(
            child: Focus(
              onKeyEvent: (node, event) {
                if (event is KeyDownEvent &&
                    (event.logicalKey == LogicalKeyboardKey.enter ||
                        event.logicalKey == LogicalKeyboardKey.numpadEnter) &&
                    !HardwareKeyboard.instance.isShiftPressed) {
                  _send();
                  return KeyEventResult.handled;
                }
                return KeyEventResult.ignored;
              },
              child: TextField(
                controller: _input,
                focusNode: _focus,
                autofocus: true,
                minLines: 1,
                maxLines: 8,
                keyboardType: TextInputType.multiline,
                textInputAction: TextInputAction.newline,
                decoration: InputDecoration(
                  hintText: offline
                      ? 'Non connesso: il messaggio partirà appena torna la connessione'
                      : 'Scrivi ad Alfred…  (Invio per mandare, Maiusc+Invio per andare a capo)',
                  filled: true,
                  contentPadding: const EdgeInsets.symmetric(
                    horizontal: 16,
                    vertical: 14,
                  ),
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(22),
                  ),
                ),
              ),
            ),
          ),
          const SizedBox(width: 10),
          IconButton.filled(
            tooltip: 'Invia',
            style: IconButton.styleFrom(
              backgroundColor: AlfredColors.orange,
              padding: const EdgeInsets.all(14),
            ),
            icon: const Icon(Icons.send_rounded, color: Colors.white),
            onPressed: _send,
          ),
        ],
      ),
    );
  }
}

class _Bubble extends StatelessWidget {
  const _Bubble({
    required this.m,
    required this.st,
    required this.openResearch,
  });
  final ChatMsg m;
  final AlfredState st;
  final void Function(int id) openResearch;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final mine = m.fromMe;
    final bg = mine ? AlfredColors.orange : Theme.of(context).cardTheme.color;
    final fg = mine ? Colors.white : scheme.onSurface;

    Widget content;
    if (m.recipe != null) {
      content = _CardButton(
        icon: Icons.restaurant_menu_rounded,
        title: m.recipe!.s('title'),
        subtitle:
            'Ricetta · ${m.recipe!.objs('ingredients').length} ingredienti',
        onTap: () => showRecipeDialog(context, st, m.recipe!),
      );
    } else if (m.report != null) {
      content = _CardButton(
        icon: Icons.insights_rounded,
        title: m.report!.s('title'),
        subtitle: 'Resoconto del mese',
        onTap: () => showReportDialog(context, m.report!),
      );
    } else if (m.research != null) {
      final r = m.research!;
      content = _CardButton(
        icon: Icons.travel_explore_rounded,
        title: r.s('title', r.s('question')),
        subtitle: r.sn('summary') ?? 'Ricerca pronta · ${r.i('sources')} fonti',
        onTap: () => openResearch(r.i('id')),
      );
    } else if (mine) {
      content = Text(
        m.text,
        style: TextStyle(color: fg, fontSize: 14.5, height: 1.4),
      );
    } else {
      content = MarkdownView(m.text);
    }

    return Align(
      alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 760),
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 5),
          child: Column(
            crossAxisAlignment: mine
                ? CrossAxisAlignment.end
                : CrossAxisAlignment.start,
            children: [
              if (!mine && m.agent != null)
                Padding(
                  padding: const EdgeInsets.only(left: 6, bottom: 3),
                  child: Text(
                    capitalize(m.agent!),
                    style: const TextStyle(
                      fontSize: 12,
                      color: AlfredColors.orangeDark,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 14,
                  vertical: 10,
                ),
                decoration: BoxDecoration(
                  color: bg,
                  borderRadius: BorderRadius.only(
                    topLeft: const Radius.circular(16),
                    topRight: const Radius.circular(16),
                    bottomLeft: Radius.circular(mine ? 16 : 4),
                    bottomRight: Radius.circular(mine ? 4 : 16),
                  ),
                  border: mine
                      ? null
                      : Border.all(
                          color: scheme.outlineVariant.withValues(alpha: 0.6),
                        ),
                ),
                child: content,
              ),
              if (m.suggestion != null)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Wrap(
                    spacing: 8,
                    children: [
                      FilledButton.tonal(
                        onPressed: () => st.answerSuggestion(m, true),
                        child: Text(
                          m.suggestion!.s('acceptLabel', 'Sì, fallo'),
                        ),
                      ),
                      TextButton(
                        onPressed: () => st.answerSuggestion(m, false),
                        child: Text(
                          m.suggestion!.s('declineLabel', 'No, grazie'),
                        ),
                      ),
                    ],
                  ),
                ),
              Padding(
                padding: const EdgeInsets.only(top: 2, left: 4, right: 4),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      hhmm(m.ts),
                      style: const TextStyle(
                        fontSize: 11,
                        color: AlfredColors.muted,
                      ),
                    ),
                    if (mine) ...[
                      const SizedBox(width: 4),
                      Icon(
                        switch (m.status) {
                          MsgStatus.pending => Icons.schedule_rounded,
                          MsgStatus.sent => Icons.check_rounded,
                          MsgStatus.delivered => Icons.done_all_rounded,
                        },
                        size: 14,
                        color: AlfredColors.muted,
                      ),
                    ],
                    if (!mine && m.rateable) ...[
                      const SizedBox(width: 6),
                      _Rate(
                        icon: Icons.thumb_up_alt_outlined,
                        active: m.rating == 1,
                        onTap: () => st.rate(m, 1),
                      ),
                      _Rate(
                        icon: Icons.thumb_down_alt_outlined,
                        active: m.rating == -1,
                        onTap: () async {
                          if (m.rating == -1) {
                            st.rate(m, -1);
                            return;
                          }
                          final why = await askText(
                            context,
                            'Cosa non andava?',
                            hint: 'Facoltativo: aiuta ad addestrare l\'esperto',
                            ok: 'Invia',
                            maxLines: 3,
                          );
                          st.rate(m, -1, why);
                        },
                      ),
                    ],
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _Rate extends StatelessWidget {
  const _Rate({required this.icon, required this.active, required this.onTap});
  final IconData icon;
  final bool active;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return IconButton(
      visualDensity: VisualDensity.compact,
      iconSize: 16,
      onPressed: onTap,
      icon: Icon(
        icon,
        color: active ? AlfredColors.orange : AlfredColors.muted,
      ),
      style: IconButton.styleFrom(
        backgroundColor: active
            ? AlfredColors.orange.withValues(alpha: 0.12)
            : null,
      ),
    );
  }
}

class _CardButton extends StatelessWidget {
  const _CardButton({
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.onTap,
  });
  final IconData icon;
  final String title;
  final String subtitle;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: onTap,
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(
              color: AlfredColors.orangeSoft,
              borderRadius: BorderRadius.circular(10),
            ),
            child: Icon(icon, color: AlfredColors.orange),
          ),
          const SizedBox(width: 12),
          Flexible(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                Text(
                  subtitle,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    fontSize: 12.5,
                    color: AlfredColors.muted,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 8),
          const Icon(Icons.chevron_right_rounded, color: AlfredColors.muted),
        ],
      ),
    );
  }
}

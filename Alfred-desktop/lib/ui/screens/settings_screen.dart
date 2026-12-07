import 'package:flutter/material.dart';

import '../../core/util.dart';
import '../../net/socket.dart';
import '../../state/alfred_state.dart';
import '../theme.dart';
import '../widgets/common.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key, required this.st});
  final AlfredState st;

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  late final _url = TextEditingController(text: widget.st.settings.url);
  late final _token = TextEditingController(text: widget.st.settings.token);
  bool _show = false;

  AlfredState get st => widget.st;

  @override
  void dispose() {
    _url.dispose();
    _token.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: st,
      builder: (context, _) {
        final g = st.google;
        return AppPage(
          title: 'Impostazioni',
          child: ListView(
            padding: const EdgeInsets.all(24),
            children: [
              Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 720),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Panel(
                        title: 'Server',
                        trailing: _connPill(),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            TextField(
                              controller: _url,
                              decoration: const InputDecoration(
                                labelText: 'Indirizzo',
                                hintText:
                                    'wss://alfred-ai-be.duckdns.org/ws/agent',
                              ),
                            ),
                            const SizedBox(height: 12),
                            TextField(
                              controller: _token,
                              obscureText: !_show,
                              decoration: InputDecoration(
                                labelText: 'Token',
                                helperText:
                                    'Lo stesso del telefono (Impostazioni → Server), o uno nuovo creato con '
                                    'python -m alfred_agents.auth new <famiglia> <persona>',
                                suffixIcon: IconButton(
                                  icon: Icon(
                                    _show
                                        ? Icons.visibility_off_outlined
                                        : Icons.visibility_outlined,
                                  ),
                                  onPressed: () =>
                                      setState(() => _show = !_show),
                                ),
                              ),
                            ),
                            if (st.problem != null) ...[
                              const SizedBox(height: 10),
                              Text(
                                st.problem!,
                                style: const TextStyle(
                                  color: AlfredColors.danger,
                                ),
                              ),
                            ],
                            const SizedBox(height: 14),
                            Row(
                              children: [
                                FilledButton(
                                  onPressed: () async {
                                    await st.saveServer(_url.text, _token.text);
                                    st.toast('Salvato: mi collego…');
                                  },
                                  child: const Text('Salva e collegati'),
                                ),
                                const SizedBox(width: 8),
                                TextButton(
                                  onPressed: st.reconnect,
                                  child: const Text('Riprova adesso'),
                                ),
                                const Spacer(),
                                Text(
                                  'Dispositivo: ${st.settings.deviceId}',
                                  style: const TextStyle(
                                    fontSize: 12,
                                    color: AlfredColors.muted,
                                  ),
                                ),
                              ],
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 16),
                      Panel(
                        title: 'Notifiche',
                        child: SwitchListTile(
                          contentPadding: EdgeInsets.zero,
                          title: const Text('Notifiche di Windows'),
                          subtitle: const Text(
                            'Risposte, proposte da confermare e ricerche pronte, quando la finestra '
                            'di Alfred non è in primo piano',
                          ),
                          value: st.settings.notifications,
                          onChanged: (v) async {
                            await st.settings.setNotifications(v);
                            setState(() {});
                          },
                        ),
                      ),
                      const SizedBox(height: 16),
                      Panel(
                        title: 'Account Google',
                        trailing: IconButton(
                          tooltip: 'Aggiorna',
                          icon: const Icon(Icons.refresh_rounded, size: 18),
                          onPressed: st.refreshGoogle,
                        ),
                        child: g == null
                            ? const Text(
                                'Stato sconosciuto (serve la connessione).',
                                style: TextStyle(color: AlfredColors.muted),
                              )
                            : !g.b('configured')
                            ? const Text(
                                'Il server non ha le credenziali Google configurate.',
                                style: TextStyle(color: AlfredColors.muted),
                              )
                            : Column(
                                crossAxisAlignment: CrossAxisAlignment.stretch,
                                children: [
                                  Text(
                                    g.b('connected')
                                        ? 'Collegato come ${g.s('email')}: '
                                              '${[if (g.b('calendar')) 'Calendario', if (g.b('gmail')) 'Gmail'].join(' e ')}'
                                        : 'Non collegato: Alfred non vede calendario e posta.',
                                  ),
                                  const SizedBox(height: 10),
                                  Align(
                                    alignment: Alignment.centerLeft,
                                    child: g.b('connected')
                                        ? OutlinedButton(
                                            onPressed: st.disconnectGoogle,
                                            child: const Text('Scollega'),
                                          )
                                        : FilledButton(
                                            onPressed: st.connectGoogle,
                                            child: const Text(
                                              'Collega (si apre il browser)',
                                            ),
                                          ),
                                  ),
                                ],
                              ),
                      ),
                      const SizedBox(height: 16),
                      const Panel(
                        title: 'Cosa resta sul telefono',
                        child: Text(
                          'La voce ("Alfred…"), la fotocamera (foto dei piatti, codici a barre della dispensa, coach che '
                          'conta le ripetizioni), Health Connect, il diario dei pasti e i promemoria dei programmi '
                          'funzionano dall\'app Android. Tutto il resto è condiviso: quello che fai qui lo ritrovi sul '
                          'telefono e viceversa.',
                          style: TextStyle(height: 1.45),
                        ),
                      ),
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

  Widget _connPill() => switch (st.conn) {
    Conn.connected => const Pill(
      'Connesso',
      color: AlfredColors.online,
      icon: Icons.circle,
    ),
    Conn.connecting => const Pill('Connessione…', color: AlfredColors.warning),
    Conn.disconnected => const Pill('Non connesso', color: AlfredColors.danger),
  };
}

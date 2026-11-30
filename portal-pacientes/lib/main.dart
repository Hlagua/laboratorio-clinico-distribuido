import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_web_plugins/url_strategy.dart';

import 'api.dart';
import 'comun.dart';
import 'pantallas/acceso.dart';
import 'pantallas/inicio.dart';
import 'pantallas/pago_resultado.dart';
import 'pantallas/panel.dart';

final sesion = Sesion();
final api = Api(sesion);

void main() {
  // URLs limpias (/pagos/resultado) para que Stripe pueda volver al portal.
  usePathUrlStrategy();
  runApp(const PortalPacientes());
}

class PortalPacientes extends StatelessWidget {
  const PortalPacientes({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Laboratorio Clínico · Portal de pacientes',
      debugShowCheckedModeBanner: false,
      // Calendarios y textos de los controles en español.
      locale: const Locale('es'),
      supportedLocales: const [Locale('es')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: verde, primary: verde),
        scaffoldBackgroundColor: const Color(0xFFF4F7F6),
        cardTheme: const CardThemeData(elevation: 0.5, margin: EdgeInsets.symmetric(vertical: 6)),
        inputDecorationTheme: const InputDecorationTheme(border: OutlineInputBorder(), isDense: true),
      ),
      // La pantalla de mantenimiento se dibuja encima de cualquier página y la bloquea.
      builder: (context, hijo) => Stack(fit: StackFit.expand, children: [?hijo, const PantallaMantenimiento()]),
      onGenerateRoute: (ajustes) {
        final uri = Uri.parse(ajustes.name ?? '/');
        final Widget pantalla = switch (uri.path) {
          '/ingresar' || '/login' => const Acceso(registro: false),
          '/registro' => const Acceso(registro: true),
          '/panel' => sesion.autenticado ? const Panel() : const Acceso(registro: false),
          '/pagos/resultado' => PagoResultado(parametros: uri.queryParameters),
          _ => const Inicio(),
        };
        return MaterialPageRoute(builder: (_) => pantalla, settings: ajustes);
      },
    );
  }
}

/// Pantalla completa "Sistema en mantenimiento".
/// - Aparece sola, sin recargar: cuando una petición falla por falta de servidor o
///   cuando el latido a /health (cada 10 s) deja de responder.
/// - Al volver el sistema se quita SIN recargar la página: la sesión, la pantalla
///   y lo escrito en los formularios se conservan.
class PantallaMantenimiento extends StatefulWidget {
  const PantallaMantenimiento({super.key});

  @override
  State<PantallaMantenimiento> createState() => _PantallaMantenimientoState();
}

class _PantallaMantenimientoState extends State<PantallaMantenimiento> {
  static const _latido = Duration(seconds: 10);
  static const _reintento = Duration(seconds: 5);
  Timer? _reloj;
  bool _revisando = false;

  @override
  void initState() {
    super.initState();
    sesion.addListener(_alCambiar);
    _programar(_latido);
  }

  @override
  void dispose() {
    sesion.removeListener(_alCambiar);
    _reloj?.cancel();
    super.dispose();
  }

  void _alCambiar() {
    if (sesion.caido) _programar(_reintento); // una petición falló: se reintenta pronto
    if (mounted) setState(() {});
  }

  void _programar(Duration d) {
    _reloj?.cancel();
    _reloj = Timer(d, _revisar);
  }

  Future<void> _revisar() async {
    if (_revisando) return;
    if (mounted) setState(() => _revisando = true);
    try {
      var ok = await sistemaDisponible();
      // Con el sistema bien, una falla aislada se confirma antes de bloquear la pantalla.
      if (!ok && !sesion.caido) {
        await Future<void>.delayed(const Duration(milliseconds: 1500));
        ok = await sistemaDisponible();
      }
      sesion.marcarCaido(!ok);
    } finally {
      if (mounted) setState(() => _revisando = false);
      _programar(sesion.caido ? _reintento : _latido);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!sesion.caido) return const SizedBox.shrink();
    return Positioned.fill(
      child: Material(
        color: const Color(0xF7F4F7F6),
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(16),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 460),
              child: Semantics(
                liveRegion: true,
                child: Card(
                  child: Padding(
                    padding: const EdgeInsets.fromLTRB(28, 32, 28, 24),
                    child: Column(mainAxisSize: MainAxisSize.min, children: [
                      Container(
                        width: 48,
                        height: 48,
                        alignment: Alignment.center,
                        decoration: BoxDecoration(color: verde, borderRadius: BorderRadius.circular(10)),
                        child: const Text('+', style: TextStyle(color: Colors.white, fontSize: 32, fontWeight: FontWeight.w800, height: 1)),
                      ),
                      const SizedBox(height: 16),
                      Text('Sistema en mantenimiento', style: Theme.of(context).textTheme.titleLarge, textAlign: TextAlign.center),
                      const SizedBox(height: 8),
                      const Text(
                        'No hay conexión con los servidores del laboratorio. Estamos trabajando para restablecer '
                        'el servicio. Sus datos están seguros y lo que estaba escribiendo se conserva en esta pantalla.',
                        textAlign: TextAlign.center,
                        style: TextStyle(color: Colors.black54, height: 1.5),
                      ),
                      const SizedBox(height: 20),
                      FilledButton(
                        onPressed: _revisando ? null : _revisar,
                        child: Text(_revisando ? 'Comprobando…' : 'Reintentar'),
                      ),
                      const SizedBox(height: 12),
                      Text('Se comprueba automáticamente cada ${_reintento.inSeconds} s.',
                          style: const TextStyle(color: Colors.black54, fontSize: 13)),
                    ]),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// Aviso que aparece cuando la API responde desde la base de contingencia.
class AvisoContingencia extends StatelessWidget {
  const AvisoContingencia({super.key});

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: sesion,
        builder: (_, _) => sesion.contingencia
            ? Container(
                width: double.infinity,
                color: const Color(0xFFFFF4D6),
                padding: const EdgeInsets.all(10),
                child: const Text(
                  'Estamos en modo de contingencia: puede consultar sus resultados, '
                  'pero las reservas y los pagos están deshabilitados temporalmente.',
                  style: TextStyle(color: ambar, fontWeight: FontWeight.w600),
                ),
              )
            : const SizedBox.shrink(),
      );
}

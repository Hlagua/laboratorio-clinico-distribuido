import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../comun.dart';
import '../main.dart';
import 'extras.dart';
import 'turnos.dart';

/// Detalle de una solicitud: resultados, PDF y pago.
class DetalleSolicitud extends StatefulWidget {
  const DetalleSolicitud({super.key, required this.id});
  final int id;

  @override
  State<DetalleSolicitud> createState() => _DetalleSolicitudState();
}

class _DetalleSolicitudState extends State<DetalleSolicitud> {
  late Future<Map<String, dynamic>> _s = _cargar();
  bool _procesando = false;

  Future<Map<String, dynamic>> _cargar() async => await api.get('/api/solicitudes/${widget.id}') as Map<String, dynamic>;

  Future<void> _pagarConTarjeta() async {
    final titular = await pedirTitular(context);
    if (titular == null || !mounted) return;
    setState(() => _procesando = true);
    try {
      final r = await api.post('/api/pagos/checkout', {'solicitud_id': widget.id, 'titular': titular}) as Map<String, dynamic>;
      api.irA(r['checkout_url'] as String); // página segura de Stripe
    } catch (e) {
      if (mounted) mostrarMensaje(context, '$e', error: true);
      if (mounted) setState(() => _procesando = false);
    }
  }

  Future<void> _documento(String ruta, String tipo, {String? nombre}) async {
    try {
      await api.abrirArchivo(ruta, tipo, nombre: nombre);
    } catch (e) {
      if (mounted) mostrarMensaje(context, '$e', error: true);
    }
  }

  /// Sucursal, fecha y hora para unos exámenes que aún no tienen turno (por ejemplo, los que ordenó el médico).
  Future<void> _elegirTurno(Map<String, dynamic> s) async {
    final r = await Navigator.push<Map<String, dynamic>>(
        context, MaterialPageRoute(builder: (_) => DondeYCuando(conExternos: false, sucursal: s['laboratorio_id'] as int?)));
    if (r == null || !mounted) return;
    try {
      await api.put('/api/solicitudes/${widget.id}/turno', {'franja_id': r['franja_id']});
      if (mounted) mostrarMensaje(context, 'Turno reservado.');
      setState(() => _s = _cargar());
    } catch (e) {
      if (mounted) mostrarMensaje(context, '$e', error: true);
    }
  }

  /// Turno de toma de muestras con "Cómo llegar", o el botón para elegirlo.
  Widget _turno(Map<String, dynamic> s) {
    if (s['tipo'] != 'EXAMENES' || s['laboratorio_propio'] == false) return const SizedBox.shrink();
    final conTurno = s['cita_fecha'] != null && ['PENDIENTE_PAGO', 'CONFIRMADA'].contains(s['cita_estado']);
    if (conTurno) {
      return TarjetaSucursal(
        nombre: s['laboratorio'] as String? ?? 'Laboratorio',
        direccion: s['laboratorio_direccion'] as String?,
        lat: s['latitud'],
        lng: s['longitud'],
        fecha: s['cita_fecha'] as String?,
        hora: s['cita_hora'],
        titulo: s['estado'] == 'REGISTRADA' ? 'Su turno (se confirma al pagar)' : 'Su turno para la toma de muestras',
      );
    }
    if (!['REGISTRADA', 'PAGADA'].contains(s['estado'])) return const SizedBox.shrink();
    return Card(
      color: const Color(0xFFE6F2EE),
      child: ListTile(
        leading: const Icon(Icons.event_available, color: verde),
        title: const Text('Elija dónde y cuándo hacerse los exámenes'),
        subtitle: const Text('Sucursal, fecha y hora para la toma de muestras.'),
        trailing: FilledButton(onPressed: () => _elegirTurno(s), child: const Text('Elegir')),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Detalle del pedido'), backgroundColor: verdeOscuro, foregroundColor: Colors.white),
      body: Centrado(
        child: Cargando<Map<String, dynamic>>(
          futuro: _s,
          reintentar: () => setState(() => _s = _cargar()),
          constructor: (s) {
            final examenes = (s['examenes'] as List).cast<Map<String, dynamic>>();
            final consulta = s['tipo'] == 'CONSULTA';
            final conResultados = !consulta && examenes.any((e) => e['resultado_id'] != null);
            return ListaConSubir(padding: const EdgeInsets.all(16), children: [
              Row(children: [
                Expanded(child: Text(s['codigo'] as String, style: Theme.of(context).textTheme.headlineSmall)),
                Etiqueta(s['estado'] as String?),
              ]),
              Text(consulta
                  ? 'Consulta con Dr(a). ${s['medico']} · ${fechaHora(s['created_at'])}'
                  : '${fechaHora(s['created_at'])} · Total ${dinero(s['total'])}'
                      '${s['medico_id'] != null ? ' · Ordenado por ${s['medico']}' : ''}'),
              const SizedBox(height: 12),
              _turno(s),
              // Elegir otro laboratorio (antes de pagar) o, si ya es externo, subir su resultado en PDF.
              OtroLaboratorio(s: s, alCambiar: () => setState(() => _s = _cargar())),
              if (s['estado'] == 'REGISTRADA' && s['laboratorio_propio'] != false)
                Card(
                  color: const Color(0xFFFFF4D6),
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      const Text('Revise su pedido antes de pagar', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16)),
                      const SizedBox(height: 10),
                      ResumenPedido(s),
                      const SizedBox(height: 14),
                      Wrap(spacing: 10, runSpacing: 8, children: [
                        FilledButton.icon(
                          onPressed: _procesando ? null : _pagarConTarjeta,
                          icon: const Icon(Icons.credit_card),
                          label: const Text('Pagar con tarjeta'),
                        ),
                        // De momento todo cobro pasa por la pasarela (Stripe); la transferencia simulada
                        // queda solo en la API para las pruebas automáticas.
                      ]),
                      const SizedBox(height: 6),
                      const Text('El pago con tarjeta se procesa en la página segura de Stripe (modo de prueba).',
                          style: TextStyle(fontSize: 12, color: Colors.grey)),
                    ]),
                  ),
                ),
              if (['PAGADA', 'EN_PROCESO', 'COMPLETADA'].contains(s['estado']))
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      const Text('Pedido pagado', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16)),
                      const SizedBox(height: 10),
                      ResumenPedido(s),
                      const SizedBox(height: 10),
                      Wrap(spacing: 10, runSpacing: 8, children: [
                        OutlinedButton.icon(
                          icon: const Icon(Icons.receipt_long),
                          label: const Text('Factura (PDF)'),
                          onPressed: () => _documento('/api/pagos/factura/${widget.id}', 'application/pdf'),
                        ),
                        OutlinedButton.icon(
                          icon: const Icon(Icons.code),
                          label: const Text('Factura (XML)'),
                          onPressed: () => _documento('/api/pagos/factura/${widget.id}?formato=xml', 'application/xml',
                              nombre: 'factura-${s['codigo']}.xml'),
                        ),
                      ]),
                    ]),
                  ),
                ),
              if (conResultados)
                Align(
                  alignment: Alignment.centerLeft,
                  child: OutlinedButton.icon(
                    onPressed: () async {
                      try {
                        await api.abrirPdf('/api/solicitudes/${widget.id}/pdf');
                      } catch (e) {
                        if (context.mounted) mostrarMensaje(context, '$e', error: true);
                      }
                    },
                    icon: const Icon(Icons.picture_as_pdf),
                    label: const Text('Descargar resultados en PDF'),
                  ),
                ),
              if (!consulta) for (final ex in examenes) _Examen(ex),
              if (['EN_PROCESO', 'COMPLETADA'].contains(s['estado'])) _Recetas(solicitudId: widget.id),
            ]);
          },
        ),
      ),
    );
  }
}

class _Examen extends StatelessWidget {
  const _Examen(this.ex);
  final Map<String, dynamic> ex;

  @override
  Widget build(BuildContext context) {
    final valores = (ex['valores'] as List).cast<Map<String, dynamic>>();
    // Cada observación una sola vez (si se guardó dos veces el mismo texto, no se repite en pantalla).
    final vistas = <String>{};
    final obs = (ex['observaciones_medicas'] as List).cast<Map<String, dynamic>>()
        .where((o) => vistas.add('${o['medico']}|${o['texto']}'))
        .toList();
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(child: Text(ex['examen'] as String, style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16))),
            Etiqueta(ex['estado'] as String?),
          ]),
          if (ex['estado'] == 'ANULADO')
            const Padding(padding: EdgeInsets.only(top: 8), child: Text('Examen anulado: no se procesa ni se cobra.', style: TextStyle(color: Colors.grey)))
          else if (valores.isEmpty)
            const Padding(padding: EdgeInsets.only(top: 8), child: Text('Resultado pendiente.', style: TextStyle(color: Colors.grey)))
          else ...[
            const SizedBox(height: 8),
            for (final v in valores)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 4),
                child: Row(children: [
                  Expanded(flex: 3, child: Text(v['parametro'] as String)),
                  Expanded(
                    flex: 2,
                    child: Text(
                      '${v['valor_texto'] ?? v['valor_numerico']} ${v['unidad'] ?? ''}',
                      style: TextStyle(
                        fontWeight: FontWeight.w600,
                        color: v['fuera_rango'] == true ? rojo : null,
                      ),
                    ),
                  ),
                  Expanded(flex: 2, child: Indicador(v['nivel'] as String?)),
                  Expanded(
                    flex: 2,
                    child: Text(
                      v['valor_ref_texto'] as String? ??
                          (v['valor_ref_min'] != null ? '${v['valor_ref_min']} – ${v['valor_ref_max']}' : ''),
                      style: const TextStyle(color: Colors.grey, fontSize: 13),
                    ),
                  ),
                ]),
              ),
            if (valores.any((v) => v['fuera_rango'] == true))
              const Text('Hay valores fuera del rango de referencia (↑ alto, ↓ bajo). Consulte con su médico.',
                  style: TextStyle(color: rojo, fontSize: 12)),
          ],
          for (final o in obs)
            Container(
              margin: const EdgeInsets.only(top: 8),
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(color: const Color(0xFFE8F0FA), borderRadius: BorderRadius.circular(6)),
              child: Text('Dr(a). ${o['medico']}: ${o['texto']}'),
            ),
        ]),
      ),
    );
  }
}

/// El paciente elige sus exámenes (opcionalmente asociados a una cita) y pasa al pago.
class NuevaSolicitud extends StatefulWidget {
  const NuevaSolicitud({super.key, this.citaId});
  final int? citaId;

  @override
  State<NuevaSolicitud> createState() => _NuevaSolicitudState();
}

class _NuevaSolicitudState extends State<NuevaSolicitud> {
  late Future<List<dynamic>> _catalogo = _cargar();
  final _elegidos = <int>{};
  bool _enviando = false;
  String _buscar = '';
  int _pagina = 0;
  static const porPagina = 10;

  Future<List<dynamic>> _cargar() async => await api.get('/api/examenes/catalogo') as List<dynamic>;

  Future<void> _crear() async {
    // Sin cita previa: primero se elige dónde (sucursal u otro laboratorio) y cuándo (fecha y hora).
    Map<String, dynamic>? donde;
    if (widget.citaId == null) {
      donde = await Navigator.push<Map<String, dynamic>>(
          context, MaterialPageRoute(builder: (_) => const DondeYCuando(conExternos: true)));
      if (donde == null || !mounted) return;
    }
    setState(() => _enviando = true);
    try {
      final s = await api.post('/api/solicitudes', {
        'examenes': _elegidos.toList(),
        if (widget.citaId != null) 'cita_id': widget.citaId,
        ...?donde,
      }) as Map<String, dynamic>;
      if (mounted) {
        Navigator.pushReplacement(
            context, MaterialPageRoute(builder: (_) => DetalleSolicitud(id: s['solicitud_id'] as int)));
      }
    } catch (e) {
      if (mounted) mostrarMensaje(context, '$e', error: true);
      if (mounted) setState(() => _enviando = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Solicitar exámenes'), backgroundColor: verdeOscuro, foregroundColor: Colors.white),
      body: Centrado(
        child: Cargando<List<dynamic>>(
          futuro: _catalogo,
          reintentar: () => setState(() => _catalogo = _cargar()),
          constructor: (lista) {
            final tipos = lista.cast<Map<String, dynamic>>();
            final total = tipos.where((t) => _elegidos.contains(t['tipo_examen_id'])).fold<num>(0, (a, t) => a + (t['precio'] as num));
            // Buscador y páginas de 10; los exámenes marcados se conservan al cambiar de página.
            final filtrados = tipos
                .where((t) => _buscar.isEmpty || '${t['nombre']} ${t['categoria']} ${t['codigo']}'.toLowerCase().contains(_buscar))
                .toList();
            final paginas = (filtrados.length / porPagina).ceil().clamp(1, 1 << 30);
            final pagina = _pagina.clamp(0, paginas - 1);
            final visibles = filtrados.skip(pagina * porPagina).take(porPagina);
            return Column(children: [
              if (widget.citaId != null)
                const Padding(
                  padding: EdgeInsets.fromLTRB(16, 12, 16, 0),
                  child: Text('Los exámenes quedarán asociados a su cita. Al pagarlos, la cita queda confirmada.'),
                )
              else
                const Padding(
                  padding: EdgeInsets.fromLTRB(16, 12, 16, 0),
                  child: Text('1. Marque sus exámenes. 2. Elija la sucursal, la fecha y la hora (u otro laboratorio). 3. Pague.'),
                ),
              Expanded(
                child: ListView(padding: const EdgeInsets.all(12), children: [
                  TextField(
                    inputFormatters: [sinEmojis, LengthLimitingTextInputFormatter(80)],
                    decoration: const InputDecoration(prefixIcon: Icon(Icons.search), hintText: 'Buscar examen o categoría'),
                    onChanged: (v) => setState(() {
                      _buscar = v.trim().toLowerCase();
                      _pagina = 0;
                    }),
                  ),
                  const SizedBox(height: 6),
                  for (final t in visibles)
                    Card(
                      child: CheckboxListTile(
                        value: _elegidos.contains(t['tipo_examen_id']),
                        onChanged: (v) => setState(() => v == true
                            ? _elegidos.add(t['tipo_examen_id'] as int)
                            : _elegidos.remove(t['tipo_examen_id'])),
                        title: Text(t['nombre'] as String),
                        subtitle: Text('${t['categoria']} · ${dinero(t['precio'])}'
                            '${t['requiere_ayuno'] == true ? ' · requiere ayuno' : ''}'),
                      ),
                    ),
                  if (filtrados.isEmpty) const Padding(padding: EdgeInsets.all(24), child: Center(child: Text('Ningún examen coincide.'))),
                  if (paginas > 1)
                    Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                      IconButton(
                          onPressed: pagina > 0 ? () => setState(() => _pagina = pagina - 1) : null,
                          icon: const Icon(Icons.chevron_left)),
                      Text('Página ${pagina + 1} de $paginas (${filtrados.length} exámenes)'),
                      IconButton(
                          onPressed: pagina < paginas - 1 ? () => setState(() => _pagina = pagina + 1) : null,
                          icon: const Icon(Icons.chevron_right)),
                    ]),
                ]),
              ),
              Material(
                elevation: 6,
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Row(children: [
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
                        Text('Total: ${dinero(total)}', style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
                        Text('${_elegidos.length} examen(es) · IVA incluido · verá el detalle antes de pagar',
                            style: const TextStyle(fontSize: 12, color: Colors.grey)),
                      ]),
                    ),
                    FilledButton(
                      onPressed: _elegidos.isEmpty || _enviando ? null : _crear,
                      child: Text(_enviando ? 'Creando…' : widget.citaId == null ? 'Elegir dónde y cuándo' : 'Continuar al pago'),
                    ),
                  ]),
                ),
              ),
            ]);
          },
        ),
      ),
    );
  }
}


/// Indicador del resultado frente al rango de referencia: ↑ alto, ↓ bajo, – normal.
class Indicador extends StatelessWidget {
  const Indicador(this.nivel, {super.key});
  final String? nivel;

  @override
  Widget build(BuildContext context) {
    final (texto, color) = switch (nivel) {
      'ALTO' => ('↑ alto', rojo),
      'BAJO' => ('↓ bajo', rojo),
      'ANORMAL' => ('fuera de rango', rojo),
      _ => ('– normal', Colors.grey.shade700),
    };
    return Text(texto, style: TextStyle(color: color, fontWeight: FontWeight.w600));
  }
}

/// Resumen del pedido, como en una tienda: cada examen, luego subtotal, IVA y total.
class ResumenPedido extends StatelessWidget {
  const ResumenPedido(this.s, {super.key});
  final Map<String, dynamic> s;

  Widget _fila(String a, String b, {bool fuerte = false, double tam = 14}) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 3),
        child: Row(children: [
          Expanded(child: Text(a, style: TextStyle(fontSize: tam, fontWeight: fuerte ? FontWeight.bold : null))),
          Text(b, style: TextStyle(fontSize: tam, fontWeight: fuerte ? FontWeight.bold : null)),
        ]),
      );

  @override
  Widget build(BuildContext context) {
    final examenes = (s['examenes'] as List).cast<Map<String, dynamic>>().where((e) => e['estado'] != 'ANULADO').toList();
    final n = examenes.length;
    final consulta = s['tipo'] == 'CONSULTA';
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: const Color(0xFFF1F1F1), borderRadius: BorderRadius.circular(6)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Text('RESUMEN DEL PEDIDO', style: TextStyle(fontWeight: FontWeight.bold, letterSpacing: .5)),
        const SizedBox(height: 8),
        for (final e in examenes)
          if (e['precio_lista'] != null && (e['precio_lista'] as num) > (e['precio_unitario'] as num))
            _fila('${e['examen']}  (antes ${dinero(e['precio_lista'])}, '
                '${(100 - (e['precio_unitario'] as num) * 100 / (e['precio_lista'] as num)).round()} % de descuento)',
                dinero(e['precio_unitario']))
          else
            _fila(e['examen'] as String, dinero(e['precio_unitario'])),
        if (s['cita_id'] != null && !consulta) _fila('Cita para la toma de muestras', 'sin costo'),
        const Divider(),
        _fila(consulta ? 'Subtotal (consulta, sin IVA)' : 'Subtotal ($n ${n == 1 ? 'examen' : 'exámenes'}, sin IVA)', dinero(s['subtotal'])),
        _fila('IVA ${s['iva_porcentaje']} %', dinero(s['iva'])),
        const Divider(),
        _fila('Total del pedido', dinero(s['total']), fuerte: true, tam: 18),
        Text('(${s['iva_porcentaje']} % de IVA incluido en el precio${consulta ? '' : ' de cada examen'})',
            style: const TextStyle(fontSize: 12, color: Colors.grey)),
      ]),
    );
  }
}


/// Recetas del médico para esta solicitud: medicamentos a la izquierda e indicaciones a la derecha.
class _Recetas extends StatefulWidget {
  const _Recetas({required this.solicitudId});
  final int solicitudId;

  @override
  State<_Recetas> createState() => _RecetasState();
}

class _RecetasState extends State<_Recetas> {
  late final Future<List<dynamic>> _recetas = _cargar();

  Future<List<dynamic>> _cargar() async =>
      ((await api.get('/api/recetas/solicitud/${widget.solicitudId}')) as Map<String, dynamic>)['recetas'] as List<dynamic>;

  @override
  Widget build(BuildContext context) => FutureBuilder<List<dynamic>>(
        future: _recetas,
        builder: (context, s) {
          final recetas = (s.data ?? const []).cast<Map<String, dynamic>>();
          if (recetas.isEmpty) return const SizedBox.shrink();
          return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            for (final r in recetas) _receta(context, r),
          ]);
        },
      );

  Widget _receta(BuildContext context, Map<String, dynamic> r) {
    final items = (r['items'] as List).cast<Map<String, dynamic>>();
    const titulo = TextStyle(fontWeight: FontWeight.bold, color: verde, fontSize: 16);
    final rp = Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const Text('Rp.', style: titulo),
      for (final i in items)
        Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Text('${i['orden']}. ${i['nombre']} ${i['presentacion'] ?? ''}'
              '${i['cantidad'] != null ? '\nCantidad: ${i['cantidad']}' : ''}',
              style: const TextStyle(fontWeight: FontWeight.w600)),
        ),
    ]);
    final indicaciones = Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const Text('Indicaciones', style: titulo),
      for (final i in items)
        Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Text.rich(TextSpan(children: [
            TextSpan(text: '${i['orden']}. ${i['nombre']}: ', style: const TextStyle(fontWeight: FontWeight.w600)),
            // La dosis puede venir sola en las indicaciones (receta simple): se arma sin huecos.
            TextSpan(
                text: [
              [i['dosis'], i['frecuencia'], if (i['duracion_dias'] != null) 'por ${i['duracion_dias']} días']
                  .where((x) => x != null && '$x'.isNotEmpty)
                  .join(' '),
              i['indicaciones'] ?? '',
            ].where((x) => '$x'.isNotEmpty).join('. ')),
          ])),
        ),
      if (r['indicaciones_generales'] != null) ...[
        const SizedBox(height: 10),
        const Text('Además', style: TextStyle(fontWeight: FontWeight.bold)),
        Text(r['indicaciones_generales'] as String),
      ],
    ]);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            const Icon(Icons.medication, color: verde),
            const SizedBox(width: 8),
            Expanded(child: Text('Receta de Dr(a). ${r['medico']}', style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16))),
            OutlinedButton.icon(
              icon: const Icon(Icons.picture_as_pdf),
              label: const Text('Receta (PDF)'),
              onPressed: () async {
                try {
                  await api.abrirPdf('/api/recetas/${r['receta_id']}/pdf');
                } catch (e) {
                  if (context.mounted) mostrarMensaje(context, '$e', error: true);
                }
              },
            ),
          ]),
          if (r['diagnostico'] != null) Text('Diagnóstico: ${r['diagnostico']}', style: const TextStyle(color: Colors.grey)),
          const Divider(),
          // Como en la receta impresa: izquierda la receta, derecha las indicaciones (en el celular, una debajo de otra).
          LayoutBuilder(
            builder: (_, c) => c.maxWidth > 600
                ? IntrinsicHeight(
                    child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                      Expanded(child: rp),
                      const VerticalDivider(width: 28),
                      Expanded(child: indicaciones),
                    ]),
                  )
                : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [rp, const Divider(height: 24), indicaciones]),
          ),
        ]),
      ),
    );
  }
}


/// Dónde y cuándo hacerse los exámenes: una sucursal con fecha (en el calendario) y hora, u otro laboratorio.
/// Devuelve {'franja_id': ...} o {'laboratorio_id': ...} (externo: allá se paga y luego se sube el PDF).
class DondeYCuando extends StatefulWidget {
  const DondeYCuando({super.key, required this.conExternos, this.sucursal});
  final bool conExternos;
  final int? sucursal;

  @override
  State<DondeYCuando> createState() => _DondeYCuandoState();
}

class _DondeYCuandoState extends State<DondeYCuando> {
  Map<String, dynamic>? _lab;
  Map<String, dynamic>? _franja;
  // Laboratorio que no está en la lista: el paciente escribe el nombre y la ciudad.
  bool _otro = false;
  final _otroNombre = TextEditingController();

  @override
  void dispose() {
    _otroNombre.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final propio = _lab?['propio'] == true;
    return Scaffold(
      appBar: AppBar(title: const Text('Dónde y cuándo'), backgroundColor: verdeOscuro, foregroundColor: Colors.white),
      body: Centrado(
        child: ListaConSubir(padding: const EdgeInsets.all(16), children: [
          const Text('1. Elija la sucursal', style: TextStyle(fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          SelectorSucursal(
            conExternos: widget.conExternos,
            inicial: widget.sucursal,
            sinSeleccion: _otro,
            alElegir: (l) => setState(() {
              _lab = l;
              _franja = null;
              _otro = false;
            }),
          ),
          if (widget.conExternos)
            Card(
              color: _otro ? verde.withValues(alpha: .1) : null,
              shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12), side: BorderSide(color: _otro ? verde : Colors.grey.shade300)),
              child: Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Column(children: [
                  ListTile(
                    onTap: () => setState(() {
                      _otro = true;
                      _franja = null;
                    }),
                    leading: const Icon(Icons.add_business, color: Colors.grey),
                    title: const Text('Otro laboratorio (no está en la lista)'),
                    subtitle: const Text('Allá se paga; luego sube el PDF de sus resultados para que le lleguen a su médico.'),
                    trailing: _otro ? const Icon(Icons.check_circle, color: verde) : null,
                  ),
                  if (_otro)
                    Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 16),
                      child: TextField(
                        controller: _otroNombre,
                        autofocus: true,
                        maxLength: 200,
                        inputFormatters: [sinEmojis],
                        decoration: const InputDecoration(
                            labelText: 'Nombre del laboratorio y ciudad', hintText: 'Ej.: Laboratorio San Rafael, Riobamba'),
                        onChanged: (_) => setState(() {}),
                      ),
                    ),
                ]),
              ),
            ),
          if (_lab != null && propio && !_otro) ...[
            const SizedBox(height: 16),
            const Text('2. Elija la fecha y la hora', style: TextStyle(fontWeight: FontWeight.bold)),
            const Text('Muchos exámenes requieren ayuno: le recomendamos los primeros horarios.',
                style: TextStyle(color: Colors.grey, fontSize: 13)),
            const SizedBox(height: 6),
            SelectorTurno(
              key: ValueKey('s${_lab!['laboratorio_id']}'),
              laboratorioId: _lab!['laboratorio_id'] as int,
              cupos: true,
              alElegir: (f) => setState(() => _franja = f),
            ),
          ],
          const SizedBox(height: 20),
          if (_otro)
            FilledButton.icon(
              icon: const Icon(Icons.add_business),
              label: const Padding(padding: EdgeInsets.all(10), child: Text('Hacerme los exámenes en ese laboratorio')),
              onPressed: _otroNombre.text.trim().length < 3
                  ? null
                  : () => Navigator.pop(context, {'otro_nombre': _otroNombre.text.trim()}),
            )
          else if (_lab != null && !propio)
            FilledButton.icon(
              icon: const Icon(Icons.apartment),
              label: Padding(padding: const EdgeInsets.all(10), child: Text('Hacerme los exámenes en ${_lab!['nombre']}')),
              onPressed: () => Navigator.pop(context, {'laboratorio_id': _lab!['laboratorio_id']}),
            )
          else
            FilledButton.icon(
              icon: const Icon(Icons.check),
              label: Padding(
                padding: const EdgeInsets.all(10),
                child: Text(_franja == null
                    ? 'Elija fecha y hora'
                    : 'Confirmar: ${fechaLarga(_franja!['fecha'] as String)} a las ${hora(_franja!['hora_inicio'])}'),
              ),
              onPressed: _franja == null ? null : () => Navigator.pop(context, {'franja_id': _franja!['franja_id']}),
            ),
        ]),
      ),
    );
  }
}

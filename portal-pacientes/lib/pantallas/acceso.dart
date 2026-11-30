import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api.dart';
import '../comun.dart';
import '../main.dart';
import 'galeria.dart';

/// Login único de la plataforma y registro de pacientes.
///
/// Todos ingresan aquí. Según el rol se va al portal del paciente o al sistema
/// del personal (/admin); con varios roles se pregunta con cuál entrar.
/// Solo los pacientes pueden crear su cuenta: al personal lo crea el administrador.
class Acceso extends StatefulWidget {
  const Acceso({super.key, required this.registro});
  final bool registro;

  @override
  State<Acceso> createState() => _AccesoState();
}

class _AccesoState extends State<Acceso> {
  final _form = GlobalKey<FormState>();
  final _c = <String, TextEditingController>{
    for (final k in ['cedula', 'nombres', 'apellidos', 'telefono', 'direccion', 'email', 'password', 'confirmar'])
      k: TextEditingController(),
  };
  bool _verClave = false;

  /// Flutter Web pierde la posición del cursor al volver a un campo oculto (contraseña):
  /// la tecla de borrar no hacía nada. Al recibir el foco se deja el cursor al final.
  late final Map<String, FocusNode> _foco = {
    for (final k in ['email', 'password', 'confirmar'])
      k: FocusNode()
        ..addListener(() {
          final f = _foco[k]!;
          final ctl = _c[k]!;
          if (!f.hasFocus || ctl.text.isEmpty) return;
          // Se mueve el cursor al inicio y, en el siguiente cuadro, al final: así Flutter vuelve a
          // sincronizar el campo del navegador y la tecla de borrar funciona desde el primer intento.
          ctl.selection = const TextSelection.collapsed(offset: 0);
          WidgetsBinding.instance.addPostFrameCallback((_) {
            if (f.hasFocus) ctl.selection = TextSelection.collapsed(offset: ctl.text.length);
          });
        }),
  };

  @override
  void dispose() {
    for (final f in _foco.values) {
      f.dispose();
    }
    for (final c in _c.values) {
      c.dispose();
    }
    super.dispose();
  }
  bool _verConfirmacion = false;

  // Controles de escritura: solo dígitos en cédula y teléfono; solo letras (con tildes) y espacios en los nombres.
  static final _soloDigitos = FilteringTextInputFormatter.digitsOnly;
  static final _soloLetras = FilteringTextInputFormatter.allow(RegExp(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ' ]"));
  // Sin espacio al inicio ni dos espacios seguidos.
  static final _unEspacio = TextInputFormatter.withFunction((anterior, nuevo) {
    final limpio = nuevo.text.replaceFirst(RegExp(r'^\s+'), '').replaceAll(RegExp(r'\s{2,}'), ' ');
    return limpio == nuevo.text
        ? nuevo
        : TextEditingValue(text: limpio, selection: TextSelection.collapsed(offset: limpio.length));
  });
  DateTime? _nacimiento;
  String _sexo = 'F';
  bool _enviando = false;
  bool _buscandoCedula = false;
  String _ultimaCedula = '';

  // Cédula con la que se autocompletó el formulario: si cambia, se borra lo que se llenó con ella.
  String? _cedulaAutocompletada;
  final _autocompletados = <String>{};

  void _limpiarAutocompletado() {
    for (final k in _autocompletados) {
      _c[k]!.clear();
    }
    _autocompletados.clear();
    _cedulaAutocompletada = null;
    _nacimiento = null;
    _sexo = 'F';
  }

  Future<void> _alCambiarCedula(String valor) async {
    final ci = valor.trim();
    if (_cedulaAutocompletada != null && ci != _cedulaAutocompletada) setState(_limpiarAutocompletado);
    if (ci != _ultimaCedula && ci.length < 10) _ultimaCedula = '';
    if (!RegExp(r'^\d{10}$').hasMatch(ci) || ci == _ultimaCedula) return;
    _ultimaCedula = ci;
    setState(() => _buscandoCedula = true);
    try {
      final r = await api.get('/api/auth/cedula/$ci') as Map<String, dynamic>;
      if (!mounted || _c['cedula']!.text.trim() != ci) return;
      if (r['encontrado'] == true) {
        _cedulaAutocompletada = ci;
        final nom = (r['nombres'] as String? ?? '').trim();
        final ape = (r['apellidos'] as String? ?? '').trim();
        if (nom.isNotEmpty) {
          _autocompletados.add('nombres');
          _c['nombres']!.text = nom;
        }
        if (ape.isNotEmpty) {
          _autocompletados.add('apellidos');
          _c['apellidos']!.text = ape;
        }
        final fn = r['fecha_nacimiento'] as String?;
        if (fn != null && fn.length >= 10) {
          final dt = DateTime.tryParse(fn.substring(0, 10));
          if (dt != null) setState(() => _nacimiento = dt);
        }
        final sx = r['sexo'] as String?;
        if (sx != null && ['F', 'M', 'O'].contains(sx)) setState(() => _sexo = sx);
        final tel = (r['telefono'] as String? ?? '').trim();
        if (tel.isNotEmpty) {
          _autocompletados.add('telefono');
          _c['telefono']!.text = tel;
        }
        final dir = (r['direccion'] as String? ?? '').trim();
        if (dir.isNotEmpty) {
          _autocompletados.add('direccion');
          _c['direccion']!.text = dir;
        }
        final em = (r['email'] as String? ?? '').trim();
        if (em.isNotEmpty && _c['email']!.text.trim().isEmpty) {
          _autocompletados.add('email');
          _c['email']!.text = em;
        }
      }
    } catch (_) {
    } finally {
      if (mounted) setState(() => _buscandoCedula = false);
    }
  }

  Future<void> _enviar() async {
    if (!_form.currentState!.validate()) return;
    if (widget.registro && _nacimiento == null) {
      mostrarMensaje(context, 'Elija su fecha de nacimiento.', error: true);
      return;
    }
    setState(() => _enviando = true);
    try {
      final email = _c['email']!.text.trim().toLowerCase();
      if (widget.registro) {
        await api.post('/api/auth/registro', {
          'cedula': _c['cedula']!.text.trim(),
          'nombres': _c['nombres']!.text.trim(),
          'apellidos': _c['apellidos']!.text.trim(),
          'fecha_nacimiento': _nacimiento!.toIso8601String().substring(0, 10),
          'sexo': _sexo,
          'telefono': _c['telefono']!.text.trim(),
          'direccion': _c['direccion']!.text.trim(),
          'email': email,
          'password': _c['password']!.text,
        });
      }
      final r = await api.post('/api/auth/login', {'email': email, 'password': _c['password']!.text}) as Map<String, dynamic>;
      final usuario = r['usuario'] as Map<String, dynamic>;
      final roles = (usuario['roles'] as List).cast<String>()
          .where((x) => x == 'PACIENTE' || Sesion.rolesPersonal.contains(x)).toList();
      if (!mounted) return;
      // Entra con su rol más alto; después puede cambiarlo desde "Cambiar de rol".
      final rol = ordenRoles.firstWhere(roles.contains, orElse: () => 'PACIENTE');
      if (rol == 'PACIENTE') {
        sesion.iniciar(r['token'] as String, usuario);
        if (mounted) Navigator.pushNamedAndRemoveUntil(context, '/panel', (_) => false);
      } else {
        sesion.irAlPersonal(r['token'] as String, usuario, rol);
      }
    } catch (e) {
      if (mounted) mostrarMensaje(context, '$e', error: true);
    } finally {
      if (mounted) setState(() => _enviando = false);
    }
  }

  /// Botón × que vacía el campo (para corregir de una vez un correo o una clave mal escritos).
  /// La X para borrar aparece solo cuando el campo tiene texto.
  Widget _borrar(String campo) => ValueListenableBuilder<TextEditingValue>(
        valueListenable: _c[campo]!,
        builder: (_, valor, _) => valor.text.isEmpty
            ? const SizedBox.shrink()
            : IconButton(
                tooltip: 'Borrar',
                icon: const Icon(Icons.close, size: 18),
                onPressed: () {
                  _c[campo]!.clear();
                  _foco[campo]!.requestFocus();
                },
              ),
      );

  String? _requerido(String? v) => (v == null || v.trim().isEmpty) ? 'Obligatorio' : null;

  /// Misma regla que la API: al menos 8 caracteres, con letras y números.
  String? _clave(String? v) {
    final c = v ?? '';
    if (c.contains(RegExp(r'\s'))) return 'Sin espacios';
    if (c.length < 8) return 'Mínimo 8 caracteres';
    if (!RegExp(r'[A-Za-zÁÉÍÓÚÑáéíóúñ]').hasMatch(c) || !RegExp(r'\d').hasMatch(c)) return 'Use letras y números';
    return null;
  }

  String? _cedula(String? v) => validarCedula(v);

  @override
  Widget build(BuildContext context) {
    final reg = widget.registro;
    // La tarjeta del formulario: sin sombra, sobre fondo claro, junto a las fotos.
    final formulario = Card(
            elevation: 0,
            color: Colors.white,
            shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(16), side: BorderSide(color: Colors.grey.shade300)),
            child: Padding(
              padding: const EdgeInsets.all(20),
              child: Form(
                key: _form,
                child: AutofillGroup(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    Text(reg ? 'Regístrese como paciente' : 'Bienvenido', style: Theme.of(context).textTheme.titleLarge),
                    const SizedBox(height: 4),
                    Text(
                      reg
                          ? 'Las cuentas de médicos, laboratoristas y administradores las crea el administrador del laboratorio.'
                          : 'Un solo acceso para pacientes y personal del laboratorio. Entra con su rol principal y luego puede cambiarlo.',
                      style: const TextStyle(color: Colors.grey, fontSize: 13),
                    ),
                    const SizedBox(height: 16),
                    if (reg) ...[
                      TextFormField(
                          controller: _c['cedula'],
                          decoration: InputDecoration(
                            labelText: 'Cédula',
                            counterText: '',
                            suffixIcon: _buscandoCedula
                                ? const Padding(
                                    padding: EdgeInsets.all(12),
                                    child: SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)))
                                : null,
                          ),
                          keyboardType: TextInputType.number,
                          inputFormatters: [_soloDigitos, LengthLimitingTextInputFormatter(10)],
                          maxLength: 10,
                          onChanged: _alCambiarCedula,
                          validator: _cedula),
                      const SizedBox(height: 12),
                      Row(children: [
                        Expanded(
                            child: TextFormField(
                                controller: _c['nombres'],
                                decoration: const InputDecoration(labelText: 'Nombres', counterText: ''),
                                inputFormatters: [_soloLetras, _unEspacio, LengthLimitingTextInputFormatter(50)],
                                maxLength: 50,
                                textCapitalization: TextCapitalization.words,
                                validator: _requerido)),
                        const SizedBox(width: 12),
                        Expanded(
                            child: TextFormField(
                                controller: _c['apellidos'],
                                decoration: const InputDecoration(labelText: 'Apellidos', counterText: ''),
                                inputFormatters: [_soloLetras, _unEspacio, LengthLimitingTextInputFormatter(50)],
                                maxLength: 50,
                                textCapitalization: TextCapitalization.words,
                                validator: _requerido)),
                      ]),
                      const SizedBox(height: 12),
                      Row(children: [
                        Expanded(
                          child: FormField<DateTime>(
                            validator: (_) => _nacimiento == null ? 'Obligatorio' : null,
                            builder: (estado) => InkWell(
                              onTap: () async {
                                final d = await showDatePicker(
                                  context: context, initialDate: DateTime(1995), firstDate: DateTime(DateTime.now().year - 120, DateTime.now().month, DateTime.now().day), lastDate: DateTime.now());
                                if (d != null) setState(() => _nacimiento = d);
                              },
                              child: InputDecorator(
                                decoration: InputDecoration(labelText: 'Fecha de nacimiento', errorText: estado.errorText),
                                child: Text(_nacimiento == null ? 'Seleccionar' : _nacimiento!.toIso8601String().substring(0, 10)),
                              ),
                            ),
                          ),
                        ),
                        const SizedBox(width: 12),
                        DropdownMenu<String>(
                          key: ValueKey(_sexo),
                          width: 150,
                          initialSelection: _sexo,
                          label: const Text('Sexo'),
                          onSelected: (v) => _sexo = v ?? 'F',
                          dropdownMenuEntries: const [
                            DropdownMenuEntry(value: 'F', label: 'Femenino'),
                            DropdownMenuEntry(value: 'M', label: 'Masculino'),
                            DropdownMenuEntry(value: 'O', label: 'Sin especificar'),
                          ],
                        ),
                      ]),
                      const SizedBox(height: 12),
                      TextFormField(
                          controller: _c['telefono'],
                          decoration: const InputDecoration(labelText: 'Teléfono (opcional)', hintText: '0991234567', counterText: ''),
                          keyboardType: TextInputType.phone,
                          inputFormatters: [_soloDigitos, LengthLimitingTextInputFormatter(10)],
                          maxLength: 10,
                          validator: (v) => (v ?? '').isEmpty || RegExp(r'^0\d{8,9}$').hasMatch(v!)
                              ? null
                              : 'Entre 9 y 10 dígitos, empezando con 0'),
                      const SizedBox(height: 12),
                      TextFormField(
                          controller: _c['direccion'],
                          decoration: const InputDecoration(labelText: 'Dirección (opcional)', counterText: ''),
                          inputFormatters: [sinEmojis, LengthLimitingTextInputFormatter(250)],
                          maxLength: 250),
                      const SizedBox(height: 12),
                    ],
                    TextFormField(
                      controller: _c['email'],
                      decoration: InputDecoration(labelText: 'Correo electrónico', suffixIcon: _borrar('email')),
                      keyboardType: TextInputType.emailAddress,
                      autofillHints: const [AutofillHints.email],
                      focusNode: _foco['email'],
                      inputFormatters: [soloCaracteresCorreo, LengthLimitingTextInputFormatter(150)],
                      validator: (v) => correoValido.hasMatch((v ?? '').trim()) ? null : 'Correo no válido',
                    ),
                    const SizedBox(height: 12),
                    TextFormField(
                      controller: _c['password'],
                      decoration: InputDecoration(
                        labelText: 'Contraseña',
                        helperText: reg ? 'Al menos 8 caracteres, con letras y números (ej.: clave2026)' : null,
                        suffixIcon: Row(mainAxisSize: MainAxisSize.min, children: [
                          _borrar('password'),
                          IconButton(
                            tooltip: _verClave ? 'Ocultar contraseña' : 'Ver contraseña',
                            icon: Icon(_verClave ? Icons.visibility_off : Icons.visibility),
                            onPressed: () => setState(() => _verClave = !_verClave),
                          ),
                        ]),
                      ),
                      obscureText: !_verClave,
                      focusNode: _foco['password'],
                      inputFormatters: [sinEmojis, LengthLimitingTextInputFormatter(72)],
                      autofillHints: [reg ? AutofillHints.newPassword : AutofillHints.password],
                      validator: (v) => reg ? _clave(v) : _requerido(v),
                      onFieldSubmitted: (_) => reg ? null : _enviar(),
                    ),
                    if (reg) ...[
                      const SizedBox(height: 12),
                      TextFormField(
                        controller: _c['confirmar'],
                        decoration: InputDecoration(
                          labelText: 'Repita la contraseña',
                          suffixIcon: IconButton(
                            tooltip: _verConfirmacion ? 'Ocultar contraseña' : 'Ver contraseña',
                            icon: Icon(_verConfirmacion ? Icons.visibility_off : Icons.visibility),
                            onPressed: () => setState(() => _verConfirmacion = !_verConfirmacion),
                          ),
                        ),
                        obscureText: !_verConfirmacion,
                        focusNode: _foco['confirmar'],
                        inputFormatters: [sinEmojis, LengthLimitingTextInputFormatter(72)],
                        autofillHints: const [AutofillHints.newPassword],
                        validator: (v) => v == _c['password']!.text ? null : 'Las contraseñas no coinciden',
                        onFieldSubmitted: (_) => _enviar(),
                      ),
                    ],
                    const SizedBox(height: 20),
                    FilledButton(
                      onPressed: _enviando ? null : _enviar,
                      child: Padding(
                        padding: const EdgeInsets.all(10),
                        child: Text(_enviando ? 'Un momento…' : (reg ? 'Crear cuenta' : 'Ingresar')),
                      ),
                    ),
                    TextButton(
                      onPressed: () => Navigator.pushReplacementNamed(context, reg ? '/ingresar' : '/registro'),
                      child: Text(reg ? '¿Ya tiene cuenta? Ingrese' : '¿Es paciente y no tiene cuenta? Regístrese'),
                    ),
                  ]),
                ),
              ),
            ),
          );
    final panel = SingleChildScrollView(
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 24),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 460),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                onPressed: () => Navigator.pushNamedAndRemoveUntil(context, '/', (_) => false),
                icon: const Icon(Icons.arrow_back),
                label: const Text('Volver al inicio'),
              ),
            ),
            const SizedBox(height: 8),
            Text(reg ? 'Crear cuenta' : 'Ingresar',
                style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w700, color: verdeOscuro)),
            const SizedBox(height: 16),
            formulario,
            const SizedBox(height: 16),
            const Row(mainAxisAlignment: MainAxisAlignment.center, children: [
              Icon(Icons.lock_outline, size: 16, color: Colors.grey),
              SizedBox(width: 6),
              Flexible(
                child: Text('Conexión segura. Sus datos y resultados solo los ven usted y su médico.',
                    style: TextStyle(color: Colors.grey, fontSize: 12)),
              ),
            ]),
          ]),
        ),
      ),
    );
    return Scaffold(
      backgroundColor: const Color(0xFFF4F7F6),
      body: LayoutBuilder(
        builder: (context, c) => c.maxWidth >= 900
            // Escritorio: fotos a la izquierda, formulario a la derecha.
            ? Row(children: [
                const Expanded(flex: 11, child: Galeria()),
                Expanded(flex: 9, child: panel),
              ])
            // Celular: una franja con la foto arriba y el formulario debajo.
            : Column(children: [
                const SizedBox(height: 210, width: double.infinity, child: Galeria(compacta: true)),
                Expanded(child: panel),
              ]),
      ),
    );
  }
}

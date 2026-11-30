import { Component, inject, OnInit, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Nacimiento, nacimientoValido, SoloLetras, SoloNumeros, SoloTexto } from '../core/entrada';
import { Api, mensajeError } from '../core/api';
import { AuthService, NOMBRE_ROL, Rol } from '../core/auth';
import { fechaHora } from '../core/formato';
import { Laboratorio, UsuarioAdmin } from '../core/modelos';
import { Pagina, paginaVacia, Paginador, POR_PAGINA } from '../core/paginador';
import { Mensajes, Modal } from '../core/ui';

@Component({
  selector: 'app-usuarios',
  imports: [Mensajes, Modal, FormsModule, SoloNumeros, SoloLetras, SoloTexto, Nacimiento, Paginador],
  template: `
    <h1>Usuarios y roles</h1>
    <p class="sub">Una persona puede tener varios roles (por ejemplo, un médico que también es paciente).</p>
    <app-mensajes [error]="error" [aviso]="aviso" />
    
    <form class="card fila" (ngSubmit)="cargar(1)">
      <div class="campo"><label for="q">Buscar</label>
        <input id="q" name="q" maxlength="100" [(ngModel)]="f.q" placeholder="nombre, apellido, correo o cédula" /></div>
      <div class="campo"><label for="r">Rol</label>
        <select id="r" name="r" [(ngModel)]="f.rol"><option value="">Todos</option>
          @for (r of roles; track r) { <option [value]="r">{{ nombre(r) }}</option> }</select></div>
      <div class="campo"><label for="a">Estado</label>
        <select id="a" name="a" [(ngModel)]="f.activo"><option value="">Todos</option>
          <option value="1">Activos</option><option value="0">Inactivos</option></select></div>
      <div class="campo"><button type="submit">Buscar</button></div>
    </form>
    <div class="barra-acciones"><button type="button" (click)="nuevoUsuario.set(true)">+ Crear usuario</button></div>
    <div class="card tabla-scroll">
      <table>
        <thead><tr><th>Usuario</th><th>Cédula</th><th>Roles</th><th>Último ingreso</th><th>Estado</th><th>Agregar rol</th></tr></thead>
        <tbody>
          @for (u of usuarios().items; track u.usuario_id) {
            <tr>
              <td><strong>{{ u.nombre }}</strong><br /><small class="muted">{{ u.email }}</small></td>
              <td>{{ u.cedula }}</td>
              <td>@for (r of (u.roles ?? '').split(','); track r) { @if (r) { <span class="badge azul">{{ nombre(r) }}</span> } }
                @if (u.laboratorista_id) {
                  <div class="sucursal"><small class="muted">Sucursal:</small>
                    <select [ngModel]="u.sucursal_id" (ngModelChange)="asignarSucursal(u, $event)" [attr.aria-label]="'Sucursal de ' + u.nombre">
                      @for (s of sucursales(); track s.laboratorio_id) { <option [ngValue]="s.laboratorio_id">{{ s.nombre }}</option> }
                    </select></div>
                }</td>
              <td>{{ fechaHora(u.ultimo_login) }}</td>
              <td>
                <span [class]="u.activo ? 'badge' : 'badge rojo'">{{ u.activo ? 'activo' : 'inactivo' }}</span>
                @if (u.usuario_id !== auth.usuario()?.usuario_id) {
                  <br /><button class="secundario chico" (click)="activar(u)">{{ u.activo ? 'Desactivar' : 'Activar' }}</button>
                  <button class="secundario chico" (click)="editandoClave.set(editandoClave() === u.usuario_id ? null : u.usuario_id)">Restablecer clave</button>
                  @if (editandoClave() === u.usuario_id) {
                    <div class="fila mini clave">
                      <input [type]="verClave() ? 'text' : 'password'" autocomplete="new-password" placeholder="Clave temporal" maxlength="72" [(ngModel)]="claveNueva" />
                      <button type="button" class="secundario chico" (click)="verClave.set(!verClave())"
                              [attr.aria-label]="verClave() ? 'Ocultar clave' : 'Ver clave'">{{ verClave() ? 'Ocultar' : 'Ver' }}</button>
                      <button class="chico" [disabled]="claveNueva.length < 8" (click)="restablecer(u)">Guardar</button>
                    </div>
                    <small class="muted">Mínimo 8 caracteres con letras y números. Désela al usuario en persona.</small>
                  }
                }
              </td>
              <td>
                <div class="fila mini">
                  <select class="rol" [(ngModel)]="rolNuevo[u.usuario_id]"><option value="">—</option>
                    @for (r of roles; track r) { <option [value]="r">{{ nombre(r) }}</option> }</select>
                  @if (rolNuevo[u.usuario_id] === 'MEDICO' || rolNuevo[u.usuario_id] === 'LABORATORISTA') {
                    <input placeholder="Registro profesional" maxlength="30" [(ngModel)]="registro[u.usuario_id]" />
                    <input soloTexto placeholder="Especialidad / área" maxlength="100" [(ngModel)]="area[u.usuario_id]" />
                  }
                  <button class="chico" [disabled]="!rolNuevo[u.usuario_id]" (click)="asignar(u)">Agregar</button>
                </div>
              </td>
            </tr>
          } @empty { <tr><td colspan="6" class="vacio">No hay usuarios con esos filtros.</td></tr> }
        </tbody>
      </table>
      <app-paginador [pagina]="usuarios()" (cambiar)="cargar($event)" />
    </div>

    @if (nuevoUsuario()) {

      <app-modal titulo="Crear usuario" (cerrar)="nuevoUsuario.set(false)">

        <form (ngSubmit)="crear()">
        <div class="fila">
          <div class="campo"><label>Cédula @if (buscandoCedula()) { <small class="muted">(buscando…)</small> }</label>
            <input name="ce" soloNumeros [(ngModel)]="n.cedula" (ngModelChange)="alCambiarCedula($event)" maxlength="10" required /></div>
          <div class="campo"><label>Nombres</label><input name="no" soloLetras [(ngModel)]="n.nombres" required /></div>
          <div class="campo"><label>Apellidos</label><input name="ap" soloLetras [(ngModel)]="n.apellidos" required /></div>
        </div>
        <div class="fila">
          <div class="campo"><label>Fecha de nacimiento</label><input type="date" name="fn" nacimiento [(ngModel)]="n.fecha_nacimiento" required /></div>
          <div class="campo"><label>Sexo</label><select name="se" [(ngModel)]="n.sexo"><option value="F">Femenino</option><option value="M">Masculino</option><option value="O">Sin especificar</option></select></div>
          <div class="campo"><label>Teléfono</label><input name="te" soloNumeros maxlength="10" [(ngModel)]="n.telefono" /></div>
        </div>
        <div class="fila">
          <div class="campo"><label>Correo</label><input type="email" name="em" maxlength="150" [(ngModel)]="n.email" required /></div>
          <div class="campo"><label>Contraseña inicial</label><input type="password" name="pw" maxlength="72" [(ngModel)]="n.password" required autocomplete="new-password" /></div>
          <div class="campo"><label>Rol</label><select name="ro" [(ngModel)]="n.rol">
            @for (r of roles; track r) { <option [value]="r">{{ nombre(r) }}</option> }</select></div>
        </div>
        @if (n.rol === 'MEDICO' || n.rol === 'LABORATORISTA') {
          <div class="fila">
            <div class="campo"><label>Registro profesional</label><input name="rp" maxlength="30" [(ngModel)]="n.registro_profesional" required /></div>
            <div class="campo"><label>{{ n.rol === 'MEDICO' ? 'Especialidad' : 'Área' }}</label><input name="es" soloTexto maxlength="100" [(ngModel)]="n.especialidad_o_area" /></div>
          </div>
        }
        <button type="submit">Crear usuario</button>
        <small class="muted"> La cédula se valida con el dígito verificador. Contraseña: mínimo 8 caracteres con letras y números.</small>
      </form>

      </app-modal>

    }
  `,
  styles: `select.rol { min-width: 150px; } .clave { margin-top: 6px; } .mini { gap: 6px; flex-wrap: nowrap; } .mini input { width: 130px; } .badge { margin: 1px; }`,
})
export class Usuarios implements OnInit {
  private readonly api = inject(Api);
  protected readonly auth = inject(AuthService);
  protected readonly fechaHora = fechaHora;
  protected readonly roles: Rol[] = ['PACIENTE', 'LABORATORISTA', 'MEDICO', 'ADMIN'];
  protected readonly usuarios = signal<Pagina<UsuarioAdmin>>(paginaVacia());
  protected readonly sucursales = signal<Laboratorio[]>([]);
  protected f = { q: '', rol: '', activo: '' };
  protected readonly error = signal('');
  protected readonly verClave = signal(false);
  protected readonly nuevoUsuario = signal(false);
  protected readonly aviso = signal('');
  protected rolNuevo: Record<number, string> = {};
  protected registro: Record<number, string> = {};
  protected area: Record<number, string> = {};
  protected readonly buscandoCedula = signal(false);
  protected n = this.vacio();

  /** Cédula con la que se autocompletó y campos que se llenaron con ella: si la cédula cambia, se borran. */
  private cedulaAuto: string | null = null;
  private camposAuto: string[] = [];

  async alCambiarCedula(valor: string) {
    const ci = (valor ?? '').trim();
    if (this.cedulaAuto && ci !== this.cedulaAuto) {
      const datos = this.n as Record<string, string>;
      for (const k of this.camposAuto) datos[k] = k === 'sexo' ? 'F' : '';
      this.cedulaAuto = null;
      this.camposAuto = [];
    }
    if (!/^\d{10}$/.test(ci)) return;
    this.buscandoCedula.set(true);
    try {
      const r = await this.api.get<{
        encontrado: boolean; nombres?: string; apellidos?: string; fecha_nacimiento?: string;
        sexo?: string; telefono?: string; email?: string;
      }>(`/api/auth/cedula/${ci}`);
      if (this.n.cedula !== ci || !r.encontrado) return;
      this.cedulaAuto = ci;
      if (r.nombres) { this.n.nombres = r.nombres; this.camposAuto.push('nombres'); }
      if (r.apellidos) { this.n.apellidos = r.apellidos; this.camposAuto.push('apellidos'); }
      if (r.fecha_nacimiento) { this.n.fecha_nacimiento = r.fecha_nacimiento.slice(0, 10); this.camposAuto.push('fecha_nacimiento'); }
      if (r.sexo && ['F', 'M', 'O'].includes(r.sexo)) { this.n.sexo = r.sexo; this.camposAuto.push('sexo'); }
      if (r.telefono && !this.n.telefono) this.n.telefono = r.telefono;
      if (r.email && !this.n.email) this.n.email = r.email;
    } catch {
    } finally {
      this.buscandoCedula.set(false);
    }
  }

  /** El laboratorista trabaja en una sucursal: ahí ve su agenda del día y registra a quien llega. */
  async asignarSucursal(u: UsuarioAdmin, laboratorioId: number) {
    this.error.set('');
    try {
      await this.api.put(`/api/usuarios/${u.usuario_id}/sucursal`, { laboratorio_id: laboratorioId });
      this.aviso.set(`${u.nombre} ahora trabaja en ${this.sucursales().find((s) => s.laboratorio_id === laboratorioId)?.nombre}.`);
      await this.cargar(this.usuarios().pagina);
    } catch (e) {
      this.error.set(mensajeError(e));
    }
  }

  ngOnInit() {
    this.api.get<Laboratorio[]>('/api/laboratorios').then((l) => this.sucursales.set(l.filter((x) => x.propio))).catch(() => undefined);
    this.cargar(1);
  }

  protected nombre(r: string) {
    return NOMBRE_ROL[r as Rol] ?? r;
  }

  private vacio() {
    return { cedula: '', nombres: '', apellidos: '', fecha_nacimiento: '', sexo: 'F', telefono: '', email: '', password: '',
      rol: 'LABORATORISTA', registro_profesional: '', especialidad_o_area: '' };
  }

  async cargar(pagina = this.usuarios().pagina) {
    try {
      this.usuarios.set(await this.api.get<Pagina<UsuarioAdmin>>('/api/usuarios', { ...this.f, pagina, por_pagina: POR_PAGINA }));
    } catch (e) {
      this.error.set(mensajeError(e));
    }
  }

  protected readonly editandoClave = signal<number | null>(null);
  protected claveNueva = '';

  async restablecer(u: UsuarioAdmin) {
    await this.ejecutar(() => this.api.post(`/api/usuarios/${u.usuario_id}/clave`, { password: this.claveNueva }),
      `Clave de ${u.nombre} restablecida; la cuenta queda desbloqueada.`);
    this.claveNueva = '';
    this.editandoClave.set(null);
  }

  async activar(u: UsuarioAdmin) {
    await this.ejecutar(() => this.api.patch(`/api/usuarios/${u.usuario_id}`, { activo: !u.activo }),
      `Usuario ${u.activo ? 'desactivado' : 'activado'}.`);
  }

  /** Médico y laboratorista necesitan registro profesional (y especialidad o área) antes de enviar. */
  private faltaProfesional(rol: string, registro?: string, area?: string): boolean {
    if (rol !== 'MEDICO' && rol !== 'LABORATORISTA') return false;
    if (!registro?.trim() || !area?.trim()) {
      this.error.set(`Para el rol ${this.nombre(rol)} escriba el registro profesional y la ${rol === 'MEDICO' ? 'especialidad' : 'área'}.`);
      return true;
    }
    return false;
  }

  async asignar(u: UsuarioAdmin) {
    const rol = this.rolNuevo[u.usuario_id];
    if (this.faltaProfesional(rol, this.registro[u.usuario_id], this.area[u.usuario_id])) return;
    await this.ejecutar(() => this.api.post(`/api/usuarios/${u.usuario_id}/roles`, {
      rol, registro_profesional: this.registro[u.usuario_id] || null, especialidad_o_area: this.area[u.usuario_id] || null,
    }), `Rol ${this.nombre(rol)} agregado a ${u.nombre}.`);
    this.rolNuevo[u.usuario_id] = '';
  }

  async crear() {
    if (this.faltaProfesional(this.n.rol, this.n.registro_profesional, this.n.especialidad_o_area)) return;
    if (!nacimientoValido(this.n.fecha_nacimiento)) {
      this.error.set('La fecha de nacimiento no puede ser futura ni de hace más de 120 años.');
      return;
    }
    await this.ejecutar(async () => {
      await this.api.post('/api/usuarios', { ...this.n, telefono: this.n.telefono || null,
        registro_profesional: this.n.registro_profesional || null, especialidad_o_area: this.n.especialidad_o_area || null });
      this.n = this.vacio();
      this.nuevoUsuario.set(false);
    }, 'Usuario creado.');
  }

  private async ejecutar(fn: () => Promise<unknown>, exito: string) {
    this.error.set('');
    this.aviso.set('');
    try {
      await fn();
      this.aviso.set(exito);
      await this.cargar();
    } catch (e) {
      this.error.set(mensajeError(e));
    }
  }
}

import { Component, computed, inject, input, OnInit, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink, RouterLinkActive } from '@angular/router';
import { Api, mensajeError } from '../core/api';
import { AuthService } from '../core/auth';
import { Diagnostico, Medicamento, Regla, TipoExamen } from '../core/modelos';
import { paginarLocal, Paginador } from '../core/paginador';
import { Buscador, Mensajes, Modal } from '../core/ui';

interface CondicionNueva { parametro_id: number | null; operador: string; valor: number | null; valor2: number | null }

const SIMBOLO: Record<string, string> = { '<': '<', '<=': '≤', '>': '>', '>=': '≥' };

@Component({
  selector: 'app-conocimiento',
  imports: [Buscador, Mensajes, Modal, FormsModule, Paginador, RouterLink, RouterLinkActive],
  template: `
    <h1>Base de conocimientos</h1>
    <p class="sub">Reglas que relacionan resultados de laboratorio con diagnósticos CIE-10. El motor las evalúa al registrar
      resultados y el médico acepta o descarta cada sugerencia; esas respuestas miden la precisión de cada regla.</p>
    <app-mensajes [error]="error" [aviso]="aviso" />
    

    <nav class="pestanas" aria-label="Secciones de la base de conocimientos">
      <a routerLink="/conocimiento/reglas" routerLinkActive="activa">Reglas diagnósticas</a>
      <a routerLink="/conocimiento/diagnosticos" routerLinkActive="activa">Diagnósticos y protocolos</a>
      <a routerLink="/conocimiento/medicamentos" routerLinkActive="activa">Medicamentos</a>
    </nav>

    @if (seccion() === 'reglas') {
    <div class="barra-acciones"><button type="button" (click)="nuevaRegla.set(true)">+ Nueva regla</button></div>
    <div class="card tabla-scroll">
      <h2>Reglas diagnósticas</h2>
      <div class="buscador"><input type="search" placeholder="Buscar por código, diagnóstico o CIE-10" [ngModel]="qr()" (ngModelChange)="qr.set($event); pr.set(1)" /></div>
      <table>
        <thead><tr><th>Regla</th><th>Si…</th><th>Sugiere</th><th>Confianza</th><th class="num">Precisión</th><th>Estado</th></tr></thead>
        <tbody>
          @for (r of vistaReglas().items; track r.regla_id) {
            <tr [class.inactiva]="!r.activa">
              <td><strong>{{ r.codigo }}</strong>
                @if (r.sexo) { <br /><small class="muted">solo {{ r.sexo === 'F' ? 'mujeres' : 'hombres' }}</small> }</td>
              <td>{{ textoCondiciones(r) }}</td>
              <td><strong>{{ r.codigo_cie10 }}</strong> {{ r.diagnostico }}<br /><small class="muted">{{ r.recomendacion }}</small></td>
              <td><span [class]="'badge ' + (r.confianza === 'ALTA' ? 'rojo' : r.confianza === 'MEDIA' ? 'ambar' : 'gris')">{{ r.confianza.toLowerCase() }}</span></td>
              <td class="num">
                @if (r.precision_pct !== null) { <strong>{{ r.precision_pct }} %</strong> } @else { — }
                <br /><small class="muted">{{ r.aceptadas }} aceptadas / {{ r.descartadas }} descartadas de {{ r.sugerencias }}</small>
              </td>
              <td>
                <span [class]="r.activa ? 'badge' : 'badge gris'">{{ r.activa ? 'activa' : 'inactiva' }}</span>
                @if (auth.tiene('ADMIN')) {
                  <br /><button class="secundario chico" (click)="alternar(r)">{{ r.activa ? 'Desactivar' : 'Activar' }}</button>
                }
              </td>
            </tr>
          } @empty { <tr><td colspan="6" class="vacio">Ninguna regla coincide.</td></tr> }
        </tbody>
      </table>
      <app-paginador [pagina]="vistaReglas()" (cambiar)="pr.set($event)" />
    </div>
    @if (auth.tiene('ADMIN')) { 
      @if (nuevaRegla()) {
        <app-modal titulo="Nueva regla" (cerrar)="nuevaRegla.set(false)">
          <form (ngSubmit)="guardar()">
          <div class="fila">
            <div class="campo"><label>Código</label><input name="c" maxlength="30" [(ngModel)]="n.codigo" placeholder="R-..." required /></div>
            <div class="campo" style="flex: 2"><label>Diagnóstico</label>
              <app-buscador [opciones]="opcionesDiagnosticos()" [(valor)]="n.diagnostico_id" marcador="Buscar por CIE-10 o nombre" /></div>
          </div>
          <div class="fila">
            <div class="campo"><label>Se cumple si</label><select name="l" [(ngModel)]="n.logica">
              <option value="TODAS">todas las condiciones</option><option value="ALGUNA">alguna condición</option></select></div>
            <div class="campo"><label>Confianza</label><select name="cf" [(ngModel)]="n.confianza">
              <option value="BAJA">baja</option><option value="MEDIA">media</option><option value="ALTA">alta</option></select></div>
            <div class="campo"><label>Sexo</label><select name="s" [(ngModel)]="n.sexo">
              <option value="">cualquiera</option><option value="F">mujeres</option><option value="M">hombres</option></select></div>
          </div>
          <h3>Condiciones</h3>
          @for (c of n.condiciones; track $index) {
            <div class="fila mini">
              <app-buscador [opciones]="opcionesParametros()" [(valor)]="c.parametro_id" marcador="Parámetro" />
              <select [name]="'o' + $index" [(ngModel)]="c.operador">
                <option value="<">&lt;</option><option value="<=">≤</option><option value=">">&gt;</option><option value=">=">≥</option><option value="ENTRE">entre</option>
              </select>
              <input type="number" step="any" min="0" max="1000000" [name]="'v' + $index" [(ngModel)]="c.valor" placeholder="valor" />
              @if (c.operador === 'ENTRE') { <input type="number" step="any" min="0" max="1000000" [name]="'v2' + $index" [(ngModel)]="c.valor2" placeholder="hasta" /> }
              <button type="button" class="secundario chico" (click)="n.condiciones.splice($index, 1)">Quitar</button>
            </div>
          }
          <button type="button" class="secundario chico" (click)="n.condiciones.push(condicion())">+ Condición</button>
          <div class="campo"><label>Recomendación al médico</label><input name="r" maxlength="500" [(ngModel)]="n.recomendacion" required /></div>
          <div class="fila">
            <div class="campo"><label>Fuente</label><input name="f" maxlength="200" [(ngModel)]="n.fuente" /></div>
            <div class="campo"><label>Guía clínica (clave en MongoDB)</label><input name="g" maxlength="50" [(ngModel)]="n.guia_clave" placeholder="diabetes, anemia…" /></div>
          </div>
          <button type="submit">Guardar regla</button>
        </form>
        </app-modal>
      }
     }
    }

    @if (seccion() === 'diagnosticos') {
    <div class="card tabla-scroll">
      <h2>Diagnósticos y protocolos</h2>
      <div class="buscador"><input type="search" placeholder="Buscar por CIE-10, diagnóstico o protocolo" [ngModel]="qd()" (ngModelChange)="qd.set($event); pd.set(1)" /></div>
      <table>
        <thead><tr><th>CIE-10</th><th>Diagnóstico</th><th>Protocolo sugerido</th></tr></thead>
        <tbody>
          @for (d of vistaDiag().items; track d.diagnostico_id) {
            <tr><td><strong>{{ d.codigo_cie10 }}</strong></td><td>{{ d.nombre }}<br /><small class="muted">{{ d.descripcion }}</small></td>
              <td>{{ d.protocolo }} @if (d.duracion_dias) { <small class="muted">({{ d.duracion_dias }} días)</small> }</td></tr>
          } @empty { <tr><td colspan="3" class="vacio">Ningún diagnóstico coincide.</td></tr> }
        </tbody>
      </table>
      <app-paginador [pagina]="vistaDiag()" (cambiar)="pd.set($event)" />
    </div>
    }

    @if (seccion() === 'medicamentos') {
    <div class="barra-acciones"><button type="button" (click)="nuevoMedicamento.set(true)">+ Agregar medicamento</button></div>
    <div class="card tabla-scroll">
      <h2>Medicamentos (vademécum)</h2>
      <p class="muted">Al recetar, el sistema propone los medicamentos de los diagnósticos sugeridos y completa su dosis e
        indicaciones al escribir el nombre. El médico puede cambiarlo todo.</p>
      <div class="buscador"><input type="search" placeholder="Buscar medicamento o diagnóstico CIE-10" [ngModel]="qm()"
        (ngModelChange)="qm.set($event); pm.set(1)" /></div>
      <table>
        <thead><tr><th>Medicamento</th><th>Dosis y frecuencia</th><th>Indicaciones</th><th>Para</th></tr></thead>
        <tbody>
          @for (m of vistaMed().items; track m.medicamento_id) {
            <tr><td><strong>{{ m.nombre }}</strong><br /><small class="muted">{{ m.presentacion }} · vía {{ m.via.toLowerCase() }}</small></td>
              <td>{{ m.dosis }} {{ m.frecuencia }}{{ m.duracion_dias ? ' · ' + m.duracion_dias + ' días' : '' }}</td>
              <td>{{ m.indicaciones }} @if (m.advertencias) { <br /><small class="advertencia">Advertencia: {{ m.advertencias }}</small> }</td>
              <td>{{ m.diagnosticos }}</td></tr>
          } @empty { <tr><td colspan="4" class="vacio">Ningún medicamento coincide.</td></tr> }
        </tbody>
      </table>
      <app-paginador [pagina]="vistaMed()" (cambiar)="pm.set($event)" />
    </div>

    @if (auth.tiene('ADMIN')) {
      @if (nuevoMedicamento()) {
        <app-modal titulo="Agregar o actualizar un medicamento" (cerrar)="nuevoMedicamento.set(false)">
          <form (ngSubmit)="guardarMedicamento()">
          <div class="fila">
            <div class="campo"><label>Nombre genérico</label><input name="mn" maxlength="120" [(ngModel)]="med.nombre" required /></div>
            <div class="campo"><label>Presentación</label><input name="mp" maxlength="120" [(ngModel)]="med.presentacion" placeholder="Tableta 500 mg" required /></div>
            <div class="campo"><label>Vía</label><input name="mv" maxlength="30" [(ngModel)]="med.via" /></div>
          </div>
          <div class="fila">
            <div class="campo"><label>Dosis</label><input name="md" maxlength="60" [(ngModel)]="med.dosis" placeholder="1 tableta (500 mg)" required /></div>
            <div class="campo"><label>Frecuencia</label><input name="mf" maxlength="60" [(ngModel)]="med.frecuencia" placeholder="cada 12 horas" required /></div>
            <div class="campo"><label>Duración (días)</label><input name="mdu" type="number" min="1" max="180" [(ngModel)]="med.duracion_dias" /></div>
          </div>
          <div class="campo"><label>Indicaciones (cómo tomarlo)</label><textarea name="mi" maxlength="1000" [(ngModel)]="med.indicaciones" required></textarea></div>
          <div class="campo"><label>Advertencias</label><input name="ma" maxlength="500" [(ngModel)]="med.advertencias" /></div>
          <div class="campo"><label>Se sugiere para (diagnósticos)</label>
            <select name="mdx" multiple size="5" [(ngModel)]="med.diagnosticos">
              @for (d of diagnosticos(); track d.diagnostico_id) { <option [ngValue]="d.diagnostico_id">{{ d.codigo_cie10 }} · {{ d.nombre }}</option> }
            </select><small class="muted">Ctrl + clic para elegir varios. Si el nombre y la presentación ya existen, se actualiza.</small></div>
          <button type="submit" [disabled]="!med.nombre || !med.presentacion || !med.dosis || !med.frecuencia || !med.indicaciones">Guardar medicamento</button>
        </form>
        </app-modal>
      }

    }
    }
  `,
  styles: `.pestanas { display: flex; flex-wrap: wrap; gap: 4px; border-bottom: 2px solid var(--borde); margin-bottom: 16px; }
    .pestanas a { padding: 8px 14px; text-decoration: none; color: var(--gris); border-radius: 6px 6px 0 0; font-weight: 600; }
    .pestanas a.activa { background: var(--verde); color: #fff; }
    .advertencia { color: var(--ambar); } select[multiple] { width: 100%; } tr.inactiva td { opacity: .55; } .mini select, .mini input { flex: 1 1 110px; } h3 { margin-top: 12px; }`,
})
export class Conocimiento implements OnInit {
  /** Sección a la vista (de la ruta /conocimiento/:seccion). */
  readonly seccion = input<string>('reglas');
  private readonly api = inject(Api);
  protected readonly auth = inject(AuthService);
  protected readonly reglas = signal<Regla[]>([]);
  protected readonly diagnosticos = signal<Diagnostico[]>([]);
  protected readonly parametros = signal<{ parametro_id: number; nombre: string }[]>([]);
  protected readonly medicamentos = signal<Medicamento[]>([]);
  protected readonly qm = signal('');
  protected readonly pm = signal(1);
  protected readonly vistaMed = computed(() => paginarLocal(this.medicamentos(), this.pm(), this.qm(),
    (m) => `${m.nombre} ${m.presentacion} ${m.diagnosticos ?? ''}`));
  protected med = this.medicamentoVacio();
  protected readonly qr = signal('');
  protected readonly pr = signal(1);
  protected readonly qd = signal('');
  protected readonly pd = signal(1);
  protected readonly vistaReglas = computed(() => paginarLocal(this.reglas(), this.pr(), this.qr(),
    (r) => `${r.codigo} ${r.codigo_cie10} ${r.diagnostico} ${r.recomendacion}`));
  protected readonly vistaDiag = computed(() => paginarLocal(this.diagnosticos(), this.pd(), this.qd(),
    (d) => `${d.codigo_cie10} ${d.nombre} ${d.descripcion} ${d.protocolo}`));
  protected readonly error = signal('');
  protected readonly opcionesDiagnosticos = computed(() =>
    this.diagnosticos().map((d) => ({ id: d.diagnostico_id, texto: `${d.codigo_cie10} · ${d.nombre}` })));
  protected readonly opcionesParametros = computed(() =>
    this.parametros().map((p) => ({ id: p.parametro_id, texto: p.nombre })));
  protected readonly nuevoMedicamento = signal(false);
  protected readonly nuevaRegla = signal(false);
  protected readonly aviso = signal('');
  protected n = this.vacia();

  async ngOnInit() {
    await this.cargar();
    if (this.auth.tiene('ADMIN')) {
      const catalogo = await this.api.get<TipoExamen[]>('/api/examenes/catalogo');
      this.parametros.set(catalogo.flatMap((t) => t.parametros.map((p) => ({ parametro_id: p.parametro_id, nombre: `${p.nombre} (${t.codigo})` }))));
    }
  }

  protected condicion(): CondicionNueva {
    return { parametro_id: null, operador: '>', valor: null, valor2: null };
  }

  private vacia() {
    return { codigo: '', diagnostico_id: null as number | null, logica: 'TODAS', confianza: 'MEDIA', sexo: '', recomendacion: '',
      fuente: '', guia_clave: '', condiciones: [this.condicion()] };
  }

  protected textoCondiciones(r: Regla): string {
    const partes = r.condiciones.map((c) => c.operador === 'ENTRE'
      ? `${c.parametro} entre ${+c.valor} y ${+(c.valor2 ?? 0)}`
      : `${c.parametro} ${SIMBOLO[c.operador]} ${+c.valor} ${c.unidad ?? ''}`.trim());
    return partes.join(r.logica === 'TODAS' ? ' y ' : ' o ');
  }

  async cargar() {
    try {
      const [r, d, m] = await Promise.all([
        this.api.get<Regla[]>('/api/conocimiento/reglas'),
        this.api.get<Diagnostico[]>('/api/conocimiento/diagnosticos'),
        this.api.get<Medicamento[]>('/api/medicamentos'),
      ]);
      this.reglas.set(r);
      this.diagnosticos.set(d);
      this.medicamentos.set(m);
    } catch (e) {
      this.error.set(mensajeError(e));
    }
  }

  async alternar(r: Regla) {
    await this.ejecutar(() => this.api.patch(`/api/conocimiento/reglas/${r.regla_id}`, { activa: !r.activa }),
      `Regla ${r.codigo} ${r.activa ? 'desactivada' : 'activada'}.`);
  }

  private medicamentoVacio() {
    return { nombre: '', presentacion: '', via: 'Oral', dosis: '', frecuencia: '', duracion_dias: null as number | null,
      indicaciones: '', advertencias: '', diagnosticos: [] as number[] };
  }

  async guardarMedicamento() {
    this.error.set('');
    this.aviso.set('');
    try {
      await this.api.post('/api/medicamentos', {
        ...this.med, duracion_dias: this.med.duracion_dias ? Number(this.med.duracion_dias) : null,
        advertencias: this.med.advertencias || null,
      });
      this.aviso.set(`Medicamento ${this.med.nombre} guardado.`);
      this.med = this.medicamentoVacio();
      this.nuevoMedicamento.set(false);
      await this.cargar();
    } catch (e) {
      this.error.set(mensajeError(e));
    }
  }

  async guardar() {
    const condiciones = this.n.condiciones
      .filter((c) => c.parametro_id && c.valor !== null)
      .map((c) => ({ parametro_id: c.parametro_id, operador: c.operador, valor: c.valor,
        ...(c.operador === 'ENTRE' ? { valor2: c.valor2 } : {}) }));
    await this.ejecutar(async () => {
      await this.api.post('/api/conocimiento/reglas', { ...this.n, sexo: this.n.sexo || null, fuente: this.n.fuente || null,
        guia_clave: this.n.guia_clave || null, condiciones });
      this.n = this.vacia();
      this.nuevaRegla.set(false);
    }, 'Regla guardada.');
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

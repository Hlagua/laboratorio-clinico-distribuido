import { Component, computed, inject, OnInit, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { SoloTexto } from '../core/entrada';
import { Api, mensajeError } from '../core/api';
import { dinero, rango } from '../core/formato';
import { TipoExamen } from '../core/modelos';
import { paginarLocal, Paginador } from '../core/paginador';
import { Mensajes, Modal } from '../core/ui';

interface ParamNuevo { nombre: string; unidad: string; valor_ref_min: number | null; valor_ref_max: number | null; valor_ref_texto: string }

@Component({
  selector: 'app-catalogo',
  imports: [Mensajes, Modal, FormsModule, Paginador, SoloTexto],
  template: `
    <h1>Exámenes</h1>
    <p class="sub">Catálogo de exámenes con sus parámetros y valores de referencia.</p>
    <app-mensajes [error]="error" [aviso]="aviso" />
    

    <div class="barra-acciones"><button type="button" (click)="nuevoExamen.set(true)">+ Nuevo examen</button></div>
    <div class="card tabla-scroll">
      <div class="buscador"><input type="search" placeholder="Buscar por código, examen, categoría o muestra" [ngModel]="q()" (ngModelChange)="q.set($event); pag.set(1)" /></div>
      <table>
        <thead><tr><th>Código</th><th>Examen</th><th>Categoría</th><th>Muestra</th><th class="num">Precio</th><th>Parámetros (referencia)</th></tr></thead>
        <tbody>
          @for (t of vista().items; track t.tipo_examen_id) {
            <tr>
              <td>{{ t.codigo }}</td>
              <td><strong>{{ t.nombre }}</strong>@if (t.requiere_ayuno) { <span class="badge ambar">ayuno</span> }</td>
              <td>{{ t.categoria }}</td><td>{{ t.tipo_muestra }}</td><td class="num">{{ dinero(t.precio) }}</td>
              <td><small>@for (p of t.parametros; track p.parametro_id) {
                {{ p.nombre }} ({{ rango(p.valor_ref_min, p.valor_ref_max, p.valor_ref_texto) }} {{ p.unidad }})@if (!$last) {, }
              }</small></td>
            </tr>
          } @empty { <tr><td colspan="6" class="vacio">Ningún examen coincide.</td></tr> }
        </tbody>
      </table>
      <app-paginador [pagina]="vista()" (cambiar)="pag.set($event)" />
    </div>

    <div class="grid dos">
      @if (nuevoExamen()) {
        <app-modal titulo="Nuevo examen" (cerrar)="nuevoExamen.set(false)">
          <form (ngSubmit)="crearExamen()">
          <div class="fila">
            <div class="campo"><label>Código</label><input name="c" maxlength="20" [(ngModel)]="ex.codigo" required /></div>
            <div class="campo"><label>Nombre</label><input name="n" maxlength="120" [(ngModel)]="ex.nombre" required /></div>
          </div>
          <div class="fila">
            <div class="campo"><label>Categoría</label><input name="ca" soloTexto maxlength="80" [(ngModel)]="ex.categoria" list="cats" required />
              <datalist id="cats">@for (c of categorias(); track c) { <option [value]="c"></option> }</datalist></div>
            <div class="campo"><label>Muestra</label><input name="m" maxlength="50" [(ngModel)]="ex.tipo_muestra" required /></div>
            <div class="campo"><label>Precio USD</label><input type="number" step="0.01" min="0.01" max="10000" name="p" [(ngModel)]="ex.precio" required /></div>
          </div>
          <label><input type="checkbox" name="a" [(ngModel)]="ex.requiere_ayuno" /> Requiere ayuno</label>
          <h3>Parámetros</h3>
          @for (p of ex.parametros; track $index) {
            <div class="fila mini">
              <input placeholder="Nombre" [name]="'pn' + $index" maxlength="100" [(ngModel)]="p.nombre" />
              <input placeholder="Unidad" [name]="'pu' + $index" maxlength="30" [(ngModel)]="p.unidad" />
              <input type="number" min="0" max="1000000" placeholder="Mín" [name]="'pmi' + $index" [(ngModel)]="p.valor_ref_min" />
              <input type="number" min="0" max="1000000" placeholder="Máx" [name]="'pma' + $index" [(ngModel)]="p.valor_ref_max" />
              <input placeholder="o texto (Negativo)" [name]="'pt' + $index" maxlength="100" [(ngModel)]="p.valor_ref_texto" />
            </div>
          }
          <div class="fila">
            <button type="button" class="secundario chico" (click)="ex.parametros.push(param())">+ Parámetro</button>
            <button type="submit">Agregar al catálogo</button>
          </div>
        </form>
        </app-modal>
      }

    </div>
  `,
  styles: `.dos { grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); } .mini input { width: 100%; flex: 1 1 80px; } h3 { margin-top: 14px; } .badge { margin-left: 6px; }`,
})
export class Catalogo implements OnInit {
  private readonly api = inject(Api);
  protected readonly dinero = dinero;
  protected readonly rango = rango;
  protected readonly catalogo = signal<TipoExamen[]>([]);
  protected readonly categorias = signal<string[]>([]);
  protected readonly q = signal('');
  protected readonly pag = signal(1);
  protected readonly vista = computed(() =>
    paginarLocal(this.catalogo(), this.pag(), this.q(), (t) => `${t.codigo} ${t.nombre} ${t.categoria} ${t.tipo_muestra}`));
  protected readonly error = signal('');
  protected readonly nuevoExamen = signal(false);
  protected readonly aviso = signal('');
  protected ex = this.examenVacio();
  ngOnInit() {
    this.cargar();
  }

  protected param(): ParamNuevo {
    return { nombre: '', unidad: '', valor_ref_min: null, valor_ref_max: null, valor_ref_texto: '' };
  }

  private examenVacio() {
    return { codigo: '', nombre: '', categoria: '', tipo_muestra: 'Sangre', precio: null as number | null, requiere_ayuno: false,
      parametros: [this.param()] };
  }

  async cargar() {
    try {
      const c = await this.api.get<TipoExamen[]>('/api/examenes/catalogo');
      this.catalogo.set(c);
      this.categorias.set([...new Set(c.map((t) => t.categoria))]);
    } catch (e) {
      this.error.set(mensajeError(e));
    }
  }

  async crearExamen() {
    const parametros = this.ex.parametros.filter((p) => p.nombre.trim()).map((p) => ({
      nombre: p.nombre.trim(), unidad: p.unidad || null, valor_ref_min: p.valor_ref_min, valor_ref_max: p.valor_ref_max,
      valor_ref_texto: p.valor_ref_texto || null,
    }));
    await this.ejecutar(async () => {
      await this.api.post('/api/examenes/catalogo', { ...this.ex, parametros });
      this.ex = this.examenVacio();
      this.nuevoExamen.set(false);
    }, 'Examen agregado al catálogo.');
  }

  private async ejecutar(fn: () => Promise<unknown>, exito: string) {
    this.error.set('');
    this.aviso.set('');
    try {
      await fn();
      if (exito) this.aviso.set(exito);
      await this.cargar();
    } catch (e) {
      this.error.set(mensajeError(e));
    }
  }
}

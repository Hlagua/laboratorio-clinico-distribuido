import { Component, computed, effect, ElementRef, HostListener, inject, input, model, output, signal, WritableSignal } from '@angular/core';

/**
 * Ventana modal para los formularios de crear y editar (en vez de tenerlos debajo de las tablas).
 * Se cierra con Escape, con la X o haciendo clic fuera. El error del formulario se muestra dentro.
 */
@Component({
  selector: 'app-modal',
  template: `
    <div class="velo" (click)="cerrar.emit()">
      <div class="ventana card" role="dialog" aria-modal="true" [attr.aria-label]="titulo()" (click)="$event.stopPropagation()"
           [style.max-width.px]="ancho()">
        <div class="cabeza">
          <h2>{{ titulo() }}</h2>
          <button type="button" class="x" (click)="cerrar.emit()" aria-label="Cerrar">&times;</button>
        </div>
        @if (error()) { <div class="alerta error" role="alert">{{ error() }}</div> }
        <ng-content />
      </div>
    </div>
  `,
  styles: `
    .velo { position: fixed; inset: 0; background: rgb(0 0 0 / 40%); z-index: 60; display: grid; place-items: start center;
            padding: 5vh 16px; overflow-y: auto; }
    .ventana { width: 100%; margin: 0; animation: entrar .15s ease-out; }
    @keyframes entrar { from { transform: translateY(-8px); opacity: 0; } to { transform: none; opacity: 1; } }
    .cabeza { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 8px; }
    .cabeza h2 { margin: 0; }
    .x { background: none; border: 0; color: var(--gris); font-size: 26px; line-height: 1; padding: 0 4px; cursor: pointer; }
    .x:hover { color: var(--tinta); }
  `,
})
export class Modal {
  readonly titulo = input.required<string>();
  readonly error = input<string>('');
  readonly ancho = input<number>(720);
  readonly cerrar = output<void>();
  private readonly el = inject(ElementRef<HTMLElement>);

  constructor() {
    // Foco en el primer campo al abrir (accesible con teclado).
    setTimeout(() => (this.el.nativeElement.querySelector('input, select, textarea') as HTMLElement | null)?.focus(), 30);
  }

  @HostListener('document:keydown.escape')
  protected escape() {
    this.cerrar.emit();
  }
}

/**
 * Mensajes de la página en tarjetas flotantes, siempre visibles aunque se esté al final de la página
 * (antes el error salía arriba del todo). El aviso se oculta solo; el error queda hasta cerrarlo.
 */
@Component({
  selector: 'app-mensajes',
  template: `
    <div class="pila" aria-live="polite">
      @if (error()(); as e) {
        <div class="tarjeta error" role="alert">
          <span>{{ e }}</span><button type="button" (click)="error().set('')" aria-label="Cerrar mensaje">&times;</button>
        </div>
      }
      @if (aviso()(); as a) {
        <div class="tarjeta ok" role="status">
          <span>{{ a }}</span><button type="button" (click)="aviso().set('')" aria-label="Cerrar mensaje">&times;</button>
        </div>
      }
    </div>
  `,
  styles: `
    .pila { position: fixed; left: 264px; bottom: 24px; z-index: 70; display: flex; flex-direction: column; gap: 8px;
            max-width: min(420px, calc(100vw - 40px)); }
    @media (max-width: 860px) { .pila { left: 16px; right: 16px; max-width: none; } }
    .tarjeta { display: flex; gap: 10px; align-items: flex-start; padding: 12px 14px; border-radius: 8px; font-weight: 600;
               box-shadow: 0 4px 16px rgb(0 0 0 / 18%); animation: entrar .2s ease-out; }
    @keyframes entrar { from { transform: translateY(8px); opacity: 0; } to { transform: none; opacity: 1; } }
    .tarjeta span { flex: 1; }
    .tarjeta button { background: none; border: 0; color: inherit; font-size: 20px; line-height: 1; padding: 0; cursor: pointer; }
    .error { background: var(--rojo-suave); color: var(--rojo); border: 1px solid #f3b9c1; }
    .ok { background: var(--verde-suave); color: var(--verde-oscuro); border: 1px solid var(--verde); }
  `,
})
export class Mensajes {
  readonly error = input.required<WritableSignal<string>>();
  readonly aviso = input<WritableSignal<string>>(signal(''));
  private reloj?: ReturnType<typeof setTimeout>;

  constructor() {
    effect(() => {
      const a = this.aviso()();
      clearTimeout(this.reloj);
      if (a) this.reloj = setTimeout(() => this.aviso().set(''), 6000);
    });
  }
}

export interface Opcion { id: number | string | null; texto: string; detalle?: string }

/**
 * Buscador en lugar de una lista desplegable larga: al escribir muestra hasta 5 coincidencias
 * (sin tapar el formulario). Con el teclado: flechas, Enter para elegir, Escape para cerrar.
 */
@Component({
  selector: 'app-buscador',
  template: `
    <div class="buscador-campo">
      <input type="search" [id]="idCampo()" [placeholder]="marcador()" [value]="consulta()" maxlength="80" autocomplete="off"
             (input)="escribir($any($event.target).value)" (focus)="abierto.set(true)" (blur)="cerrarLuego()"
             (keydown)="tecla($event)" [attr.aria-expanded]="abierto()" role="combobox" aria-autocomplete="list" />
      @if (abierto() && resultados().length) {
        <ul class="lista" role="listbox">
          @for (o of resultados(); track o.id; let i = $index) {
            <li role="option" [class.activo]="i === marcado()" [attr.aria-selected]="o.id === valor()"
                (mousedown)="$event.preventDefault(); elegir(o)">
              <span>{{ o.texto }}</span>@if (o.detalle) { <small>{{ o.detalle }}</small> }
            </li>
          }
        </ul>
      }
      @if (abierto() && consulta() && !resultados().length) { <div class="lista vacia">Sin coincidencias</div> }
    </div>
  `,
  styles: `
    .buscador-campo { position: relative; }
    input { width: 100%; }
    .lista { position: absolute; left: 0; right: 0; top: calc(100% + 2px); z-index: 80; margin: 0; padding: 4px 0; list-style: none;
             background: #fff; border: 1px solid var(--borde); border-radius: 6px; box-shadow: 0 6px 18px rgb(0 0 0 / 14%); }
    li { padding: 7px 10px; cursor: pointer; display: flex; justify-content: space-between; gap: 10px; }
    li small { color: var(--gris); }
    li.activo, li:hover { background: var(--verde-suave); }
    .vacia { padding: 8px 10px; color: var(--gris); }
  `,
})
export class Buscador {
  readonly opciones = input.required<Opcion[]>();
  readonly valor = model<number | string | null>(null);
  readonly marcador = input('Escriba para buscar…');
  readonly idCampo = input<string>('');
  protected readonly consulta = signal('');
  protected readonly abierto = signal(false);
  protected readonly marcado = signal(0);

  constructor() {
    // Muestra el texto de la opción elegida (también si el valor cambia desde afuera).
    effect(() => {
      const o = this.opciones().find((x) => x.id === this.valor());
      if (o && !this.abierto()) this.consulta.set(o.texto);
    });
  }

  private sinTildes(t: string) {
    return t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  }

  protected readonly resultados = computed(() => {
    const q = this.sinTildes(this.consulta().trim());
    const elegido = this.opciones().find((x) => x.id === this.valor());
    const todos = this.opciones();
    if (!q || (elegido && elegido.texto === this.consulta())) return todos.slice(0, 5);
    const palabras = q.split(/\s+/);
    return todos.filter((o) => palabras.every((p) => this.sinTildes(`${o.texto} ${o.detalle ?? ''}`).includes(p))).slice(0, 5);
  });

  protected escribir(t: string) {
    this.consulta.set(t);
    this.abierto.set(true);
    this.marcado.set(0);
  }

  protected elegir(o: Opcion) {
    this.valor.set(o.id);
    this.consulta.set(o.texto);
    this.abierto.set(false);
  }

  protected cerrarLuego() {
    setTimeout(() => {
      this.abierto.set(false);
      const o = this.opciones().find((x) => x.id === this.valor());
      this.consulta.set(o?.texto ?? '');
    }, 120);
  }

  protected tecla(e: KeyboardEvent) {
    const n = this.resultados().length;
    if (e.key === 'ArrowDown') { this.marcado.set(Math.min(this.marcado() + 1, n - 1)); this.abierto.set(true); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { this.marcado.set(Math.max(this.marcado() - 1, 0)); e.preventDefault(); }
    else if (e.key === 'Enter' && this.abierto() && n) { this.elegir(this.resultados()[this.marcado()]); e.preventDefault(); }
    else if (e.key === 'Escape') { this.abierto.set(false); e.stopPropagation(); }
  }
}

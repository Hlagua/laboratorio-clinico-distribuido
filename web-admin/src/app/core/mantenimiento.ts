import { Component, HostListener, inject, OnDestroy, signal } from '@angular/core';
import { NavigationEnd, Router } from '@angular/router';
import { filter } from 'rxjs';
import { EstadoSistema } from './api';

const LATIDO_MS = 10_000;        // con el sistema bien: revisa /health cada 10 s
const REINTENTO_MS = 5_000;      // en mantenimiento: cada 5 s
const ESPERA_MS = 8_000;         // tiempo máximo de cada revisión

/**
 * Pantalla completa "Sistema en mantenimiento".
 * - Aparece sola, sin recargar: cuando una petición a la API falla por falta de
 *   servidor o cuando el latido a /health deja de responder (aunque el usuario no haga nada).
 * - Bloquea el resto del sistema mientras dure.
 * - Al volver el sistema se quita SIN recargar la página: la sesión y lo escrito
 *   en los formularios se conservan. Si no había nada sin guardar, vuelve a abrir
 *   la pantalla actual para traer los datos que no alcanzaron a cargar.
 */
@Component({
  selector: 'app-mantenimiento',
  template: `
    @if (estado.caido()) {
      <div class="velo-mant" role="alertdialog" aria-modal="true" aria-labelledby="mant-titulo">
        <div class="caja">
          <div class="logo" aria-hidden="true">+</div>
          <h2 id="mant-titulo">Sistema en mantenimiento</h2>
          <p>No hay conexión con los servidores del laboratorio. Estamos trabajando para restablecer el servicio.
             Sus datos están seguros y lo que estaba escribiendo se conserva en esta pantalla.</p>
          <button type="button" (click)="revisar()" [disabled]="revisando()">
            {{ revisando() ? 'Comprobando…' : 'Reintentar' }}
          </button>
          <small>Se comprueba automáticamente cada {{ reintentoS }} s.</small>
        </div>
      </div>
    }
  `,
  styles: `
    .velo-mant { position: fixed; inset: 0; z-index: 1000; background: rgb(244 247 246 / 97%);
                 display: grid; place-items: center; padding: 16px; }
    .caja { background: #fff; border: 1px solid var(--borde); border-radius: 14px; padding: 32px 28px;
            max-width: 460px; width: 100%; text-align: center; box-shadow: 0 6px 24px rgb(0 0 0 / 8%); }
    .logo { width: 48px; height: 48px; border-radius: 10px; background: var(--verde); color: #fff; font-size: 34px;
            font-weight: 800; display: grid; place-items: center; margin: 0 auto 16px; line-height: 1; }
    h2 { margin: 0 0 8px; }
    p { color: var(--gris); line-height: 1.6; margin: 0 0 20px; }
    small { display: block; margin-top: 14px; color: var(--gris); }
  `,
})
export class Mantenimiento implements OnDestroy {
  protected readonly estado = inject(EstadoSistema);
  private readonly router = inject(Router);
  protected readonly revisando = signal(false);
  protected readonly reintentoS = REINTENTO_MS / 1000;
  private reloj?: ReturnType<typeof setTimeout>;

  constructor() {
    // Al cambiar de pantalla, lo escrito en la anterior ya no está a la vista.
    this.router.events.pipe(filter((e) => e instanceof NavigationEnd)).subscribe(() => this.estado.sinGuardar.set(false));
    this.programar(LATIDO_MS);
  }

  /** Lo que el usuario escribe (salvo buscadores) cuenta como "sin guardar" hasta que se guarda. */
  @HostListener('document:input', ['$event'])
  protected alEscribir(e: Event) {
    const el = e.target as HTMLInputElement | null;
    if (el && el.type !== 'search' && !el.closest('.velo-mant')) this.estado.sinGuardar.set(true);
  }

  private programar(ms: number) {
    clearTimeout(this.reloj);
    this.reloj = setTimeout(() => void this.revisar(), ms);
  }

  private async responde(): Promise<boolean> {
    const corte = new AbortController();
    const t = setTimeout(() => corte.abort(), ESPERA_MS);
    try {
      const r = await fetch(`/health?t=${Date.now()}`, { cache: 'no-store', signal: corte.signal });
      return r.ok;
    } catch {
      return false;
    } finally {
      clearTimeout(t);
    }
  }

  /** Latido y reintento: decide si mostrar o quitar la pantalla de mantenimiento. */
  protected async revisar() {
    if (this.revisando()) return;
    this.revisando.set(true);
    try {
      let ok = await this.responde();
      // Con el sistema bien, una falla aislada se confirma antes de bloquear la pantalla.
      if (!ok && !this.estado.caido()) {
        await new Promise((r) => setTimeout(r, 1500));
        ok = await this.responde();
      }
      if (!ok) {
        this.estado.caido.set(true);
      } else if (this.estado.caido()) {
        this.estado.caido.set(false);
        if (!this.estado.sinGuardar()) await this.recargarPantalla();
      }
    } finally {
      this.revisando.set(false);
      this.programar(this.estado.caido() ? REINTENTO_MS : LATIDO_MS);
    }
  }

  /** Vuelve a abrir la pantalla actual (sin recargar el navegador) para pedir sus datos otra vez. */
  private async recargarPantalla() {
    const url = this.router.url;
    await this.router.navigateByUrl('/recargando', { skipLocationChange: true });
    await this.router.navigateByUrl(url, { replaceUrl: true });
  }

  ngOnDestroy() {
    clearTimeout(this.reloj);
  }
}

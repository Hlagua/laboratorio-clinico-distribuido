import { Directive, ElementRef, HostListener, inject } from '@angular/core';

/** Largo máximo del campo: el que guardó el control global en data-max, su maxlength o el valor por defecto. */
function largo(el: HTMLInputElement, porDefecto: number): number {
  return Number(el.dataset['max']) || (el.maxLength > 0 ? el.maxLength : porDefecto);
}

/** Quita lo que no cumple el patrón mientras se escribe y avisa a ngModel con un nuevo evento input.
 *  Primero limpia y después corta al largo máximo (así, al pegar, no se pierden caracteres válidos). */
function filtrar(el: HTMLInputElement, permitido: RegExp, maximo: number, unEspacio = false) {
  let limpio = [...el.value].filter((c) => permitido.test(c)).join('');
  // Nombres: sin espacio al inicio ni dos espacios seguidos.
  if (unEspacio) limpio = limpio.replace(/^\s+/, '').replace(/\s{2,}/g, ' ');
  limpio = limpio.slice(0, maximo);
  if (limpio !== el.value) {
    el.value = limpio;
    el.dispatchEvent(new Event('input'));
  }
}

/** Solo dígitos (cédula, teléfono). El largo máximo se toma de maxlength. */
@Directive({ selector: 'input[soloNumeros]', host: { inputmode: 'numeric' } })
export class SoloNumeros {
  private readonly el = inject(ElementRef<HTMLInputElement>);

  @HostListener('input')
  alEscribir() {
    filtrar(this.el.nativeElement, /\d/, largo(this.el.nativeElement, 20));
  }
}

/** Hoy menos 120 años (AAAA-MM-DD): la fecha de nacimiento más antigua posible. */
export function nacimientoMinimo(): string {
  const d = new Date();
  d.setFullYear(d.getFullYear() - 120);
  return d.toISOString().slice(0, 10);
}

/** Fecha de nacimiento: entre hoy menos 120 años y hoy (el calendario no deja elegir fuera de ese rango). */
@Directive({ selector: 'input[type=date][nacimiento]', host: { '[min]': 'minimo', '[max]': 'hoy' } })
export class Nacimiento {
  protected readonly hoy = new Date().toISOString().slice(0, 10);
  protected readonly minimo = nacimientoMinimo();
}

/** ¿La fecha (AAAA-MM-DD) es un nacimiento posible? */
export function nacimientoValido(f: string): boolean {
  return /^\d{4}-\d{2}-\d{2}$/.test(f) && f >= nacimientoMinimo() && f <= new Date().toISOString().slice(0, 10);
}

/** Texto sin números (especialidad, área, categoría): letras, espacios y / , . ( ) - '. El largo sale de maxlength. */
@Directive({ selector: 'input[soloTexto]' })
export class SoloTexto {
  private readonly el = inject(ElementRef<HTMLInputElement>);

  @HostListener('input')
  alEscribir() {
    const el = this.el.nativeElement;
    filtrar(el, /[A-Za-zÁÉÍÓÚÜÑáéíóúüñ' /,.()-]/, largo(el, 100), true);
  }
}

/** Solo letras (con tildes), espacios y apóstrofo; hasta 50 caracteres (nombres y apellidos). */
@Directive({ selector: 'input[soloLetras]', host: { maxlength: '50' } })
export class SoloLetras {
  private readonly el = inject(ElementRef<HTMLInputElement>);

  @HostListener('input')
  alEscribir() {
    filtrar(this.el.nativeElement, /[A-Za-zÁÉÍÓÚÜÑáéíóúüñ' ]/, 50, true);
  }
}

"""
REF INTERNA repetida dentro de una misma hoja de la tabla base.

Cada fila se vincula a su producto de Odoo por la REF. Si dos filas de la misma hoja tienen la
misma REF, las dos apuntan al mismo producto y al sincronizar una se pisa la otra (31-12-2026:
una espuma nueva con la REF ESP0092 reemplazó a la espuma que ya la tenía, en Odoo y en la
planilla). Por eso esas filas no se sincronizan hasta corregir la planilla.

La misma REF en hojas distintas no es un error: un producto puede comprarse a varios proveedores.

`marcar` se llama al leer cada hoja y deja en cada fila repetida el texto con su ubicación
("ESPUMA BASE 2026: filas 19 y 42"), que queda guardado en TablaBase y Comparativa (`ref_repetida`).
"""


def _normal(valor) -> str:
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    return " ".join(str(valor if valor is not None else "").upper().split())


def marcar(filas: list, hoja: str) -> list:
    """
    Agrega "REF_REPETIDA" a las filas de una hoja (diccionarios de GoogleService.get_data) cuya REF
    también está en otra fila con producto. Devuelve las mismas filas.
    """
    por_ref = {}
    for fila in filas:
        ref = _normal(fila.get("REF INTERNA"))
        if ref and _normal(fila.get("PRODUCTO")):
            por_ref.setdefault(ref, []).append(fila)
    for repetidas in por_ref.values():
        if len(repetidas) < 2:
            continue
        numeros = [str(f["_FILA"]) for f in repetidas if f.get("_FILA")]
        donde = hoja + (f": filas {', '.join(numeros[:-1])} y {numeros[-1]}" if len(numeros) > 1 else "")
        for fila in repetidas:
            fila["REF_REPETIDA"] = donde[:255]
    return filas


def esta_repetida(fila) -> bool:
    return bool(getattr(fila, "ref_repetida", ""))


def separar(filas) -> tuple:
    """(filas que se pueden sincronizar, filas con la REF repetida en su hoja)."""
    filas = list(filas)
    return [f for f in filas if not esta_repetida(f)], [f for f in filas if esta_repetida(f)]


def texto_aviso(repetidas) -> str:
    """Qué no se sincroniza y cómo arreglarlo. `repetidas`: filas de TablaBase o Comparativa."""
    detalle = {}
    for f in repetidas:
        detalle.setdefault((_normal(f.ref_interna), f.ref_repetida), None)
    lineas = [f"• {ref} ({donde})" for ref, donde in detalle]
    if len(lineas) > 8:
        lineas = lineas[:8] + [f"• y {len(lineas) - 8} más"]
    return ("No se pueden sincronizar los productos con la REF INTERNA repetida en la misma hoja, porque uno "
            "reemplazaría al otro:\n" + "\n".join(lineas)
            + "\nCorrige la REF en la planilla y recarga la tabla base.")

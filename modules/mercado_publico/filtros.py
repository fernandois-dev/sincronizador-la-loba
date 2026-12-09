"""Decide si una oportunidad le sirve a la ferretería.

Busca palabras en el nombre (y en los productos, cuando hay detalle).
Las listas se pueden reemplazar con un archivo palabras.txt (ver README).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

# Rubro ferretería / construcción. Formato:
#   "pintur*"  -> raíz: calza pintura, pinturas, pinturería
#   "pala"     -> palabra completa (acepta plural): calza pala, palas; no "Palena"
FUERTES = [  # si calza una de estas, se ignoran las negativas
    "ferreter*", "materiales de construccion", "material de construccion",
    "materiales de ferreteria", "articulos de ferreteria",
]
PALABRAS = FUERTES + [
    "herramientas",
    "pintur*", "esmalte", "latex", "barniz*", "diluyente", "brocha", "rodillo",
    "tornill*", "perno", "clavo", "tuerca", "golilla", "anclaje", "candado", "cerradura",
    "bisagra", "manilla", "cemento", "hormigon", "mortero", "yeso", "impermeabiliz*",
    "silicona", "adhesivo", "pegamento", "masilla", "gasfiter*", "llave de paso",
    "pvc", "caneria", "tuberia", "fitting", "griferia", "artefactos sanitarios",
    "material electric*", "materiales electric*", "insumos electric*", "articulos electric*",
    "cable", "enchufe", "interruptor", "ampolleta", "alargador", "taladro", "esmeril",
    "disco de corte", "broca", "martillo", "alicate", "destornillador", "huincha",
    "escalera", "carretilla", "pala", "picota", "manguera", "alambre", "fierro",
    "osb", "terciado", "madera", "lija", "guante", "epp", "elementos de proteccion personal",
    "casco", "antiparra",
]

# Blandas: suelen ser obras o servicios, salvo que diga que compra productos (COMPRA)
NEGATIVAS = [
    "servicio*", "serv", "obra*", "ejecucion", "instalacion", "insatalacion", "construccion",
    "conservacion", "habilitacion", "reposicion", "reparacion", "mantencion", "mant",
    "arriendo", "consultoria", "capacitacion", "asesori*", "honorario",
]
COMPRA = ["suministro*", "adquisicion", "adq", "compra", "provision"]
# Duras: nunca son de ferretería, aunque digan "suministro"
DURAS = [
    "quirurg*", "cirugia", "clinic*", "medic*", "angioplast*", "hospitalari*",
    "suministro de energia", "energia electrica", "software", "licencia", "seguro",
    "pasaje", "alimentacion", "consulta indigena", "osteosintesis", "femur", "fractura*",
    "endomedular*", "cefalomedular*", "canulad*", "dental*", "fresas", "composite*",
    "electrocardiograma", "farmacia", "helicoptero", "curso", "ofimatica", "nitrilo",
    "vendas", "irrigacion", "rayos",
]


def _patron(palabra: str) -> str:
    p = re.escape(normalizar(palabra.rstrip("*")))
    return r"\b" + p if palabra.endswith("*") else r"\b" + p + r"(?:s|es)?\b"


def normalizar(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", t.lower()).strip()


@dataclass
class Filtro:
    palabras: list[str] = field(default_factory=lambda: list(PALABRAS))
    negativas: list[str] = field(default_factory=lambda: list(NEGATIVAS))
    fuertes: list[str] = field(default_factory=lambda: list(FUERTES))
    duras: list[str] = field(default_factory=lambda: list(DURAS))
    compra: list[str] = field(default_factory=lambda: list(COMPRA))
    minimo: int = 1  # cuántas palabras deben calzar

    @classmethod
    def desde_archivo(cls, ruta: str | Path) -> "Filtro":
        """Una palabra por línea. '+palabra' = fuerte (gana a todo), '-palabra' = negativa
        blanda (la perdona "suministro"/"adquisición"), '!palabra' = negativa dura,
        'raiz*' = raíz. '#' comenta."""
        pos, neg, fue, dur = [], [], [], []
        for linea in Path(ruta).read_text(encoding="utf-8").splitlines():
            linea = linea.split("#", 1)[0].strip()
            if not linea:
                continue
            if linea.startswith("!"):
                dur.append(linea[1:].strip())
            elif linea.startswith("-"):
                neg.append(linea[1:].strip())
            elif linea.startswith("+"):
                fue.append(linea[1:].strip())
                pos.append(linea[1:].strip())
            else:
                pos.append(linea)
        return cls(palabras=pos or list(PALABRAS), negativas=neg, fuertes=fue, duras=dur)

    def coincidencias(self, *textos: str) -> list[str]:
        """Palabras que calzan; lista vacía si no sirve o si calza una negativa."""
        t = normalizar(" ".join(x for x in textos if x))
        hallados = [p for p in self.palabras if re.search(_patron(p), t)]
        if len(hallados) < self.minimo:
            return []
        if any(re.search(_patron(p), t) for p in self.fuertes):
            return hallados

        def hay(lista):
            return any(re.search(_patron(n), t) for n in lista)

        if hay(self.duras):
            return []
        if hay(self.negativas) and not hay(self.compra):
            return []
        return hallados

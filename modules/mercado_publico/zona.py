"""Zona de despacho: deja solo oportunidades de las comunas donde La Loba puede entregar."""
from __future__ import annotations

import re

from .filtros import normalizar

REGION_MAULE = 7

# Las 30 comunas del Maule, para saber si una compra es de OTRA comuna de la región
COMUNAS_MAULE = [
    "talca", "constitucion", "curepto", "empedrado", "maule", "pelarco", "pencahue",
    "rio claro", "san clemente", "san rafael",                                   # prov. Talca
    "cauquenes", "chanco", "pelluhue",                                           # prov. Cauquenes
    "curico", "hualane", "licanten", "molina", "rauco", "romeral", "sagrada familia",
    "teno", "vichuquen",                                                         # prov. Curicó
    "linares", "colbun", "longavi", "parral", "retiro", "san javier", "villa alegre",
    "yerbas buenas",                                                             # prov. Linares
]

# Talca y alrededores (lo que pidió La Loba). Se cambia con --comuna.
ZONA_TALCA = ["talca", "san clemente", "maule", "pencahue", "pelarco", "san rafael",
              "rio claro", "curepto", "empedrado", "constitucion"]


def comunas_en(*textos: str) -> set[str]:
    """Comunas del Maule nombradas en los textos (sin tildes ni mayúsculas).

    Ojo: "maule" también es el nombre de la región ("Servicio de Salud del Maule"),
    así que solo cuenta como comuna si dice "comuna de maule" / "municipalidad de maule"
    o aparece en un campo de comuna (ver `comuna_campo`).
    """
    t = normalizar(" ".join(x for x in textos if x))
    halladas = set()
    for c in COMUNAS_MAULE:
        if c == "maule":
            if re.search(r"\b(comuna|municipalidad|i\. municipalidad|municipio) de maule\b", t):
                halladas.add(c)
        elif re.search(r"\b" + re.escape(c) + r"\b", t):
            halladas.add(c)
    return halladas


class Zona:
    def __init__(self, comunas: list[str]):
        self.comunas = {normalizar(c) for c in comunas}

    def evaluar(self, comuna_campo: str | None, *textos: str) -> str:
        """'dentro', 'fuera' o 'sin_comuna' (no se pudo saber; se deja pasar para revisar).

        comuna_campo: la comuna explícita si la API la trae (licitaciones: ComunaUnidad).
        """
        if comuna_campo:
            return "dentro" if normalizar(comuna_campo) in self.comunas else "fuera"
        halladas = comunas_en(*textos)
        if halladas & self.comunas:
            return "dentro"
        return "fuera" if halladas else "sin_comuna"

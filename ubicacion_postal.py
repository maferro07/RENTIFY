import json
import math
import re
from functools import lru_cache
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import urlopen

from config import GEOAPIFY_PUBLIC_API_KEY, GEOAPIFY_SERVER_API_KEY


LIMITES_MAPA = ("norte", "sur", "este", "oeste")


class CentroPostalNoDisponible(Exception):
    pass


def leer_area_mapa(parametros) -> dict[str, float] | None:
    if not any(limite in parametros for limite in LIMITES_MAPA):
        return None
    try:
        area = {limite: float(parametros.get(limite, "")) for limite in LIMITES_MAPA}
    except (TypeError, ValueError) as error:
        raise ValueError("Ingresa los cuatro límites del mapa.") from error

    norte, sur, este, oeste = (area[limite] for limite in LIMITES_MAPA)
    if not (-90 <= sur < norte <= 90 and -180 <= oeste <= 180 and -180 <= este <= 180 and oeste != este):
        raise ValueError("Los límites del mapa están fuera de rango.")
    return area


def centro_en_area(centro: tuple[float, float], area: dict[str, float]) -> bool:
    latitud, longitud = centro
    este, oeste = area["este"], area["oeste"]
    longitud_visible = oeste <= longitud <= este if oeste < este else longitud >= oeste or longitud <= este
    return area["sur"] <= latitud <= area["norte"] and longitud_visible


@lru_cache(maxsize=256)
def centro_postal(codigo: str) -> tuple[float, float] | None:
    if not re.fullmatch(r"[0-9]{5}", codigo):
        return None
    clave = GEOAPIFY_SERVER_API_KEY or GEOAPIFY_PUBLIC_API_KEY
    if not clave:
        raise CentroPostalNoDisponible()
    parametros = urlencode({
        "postcode": codigo,
        "country": "México",
        "filter": "countrycode:mx",
        "type": "postcode",
        "format": "json",
        "limit": 5,
        "apiKey": clave,
    })
    try:
        with urlopen(f"https://api.geoapify.com/v1/geocode/search?{parametros}", timeout=5) as respuesta:
            datos = json.load(respuesta)
    except (OSError, HTTPException, ValueError):
        raise CentroPostalNoDisponible() from None

    resultados = datos.get("results") if isinstance(datos, dict) else None
    if not isinstance(resultados, list):
        raise CentroPostalNoDisponible()
    for zona in resultados:
        if (
            isinstance(zona, dict) and zona.get("result_type") == "postcode"
            and zona.get("country_code") == "mx" and str(zona.get("postcode")) == codigo
        ):
            latitud, longitud = zona.get("lat"), zona.get("lon")
            if (isinstance(latitud, (float, int)) and isinstance(longitud, (float, int))
                    and math.isfinite(latitud) and math.isfinite(longitud)
                    and -90 <= latitud <= 90 and -180 <= longitud <= 180):
                return latitud, longitud
    return None

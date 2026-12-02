import csv
import json
import math
import os
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import click
import mysql.connector
from mysql.connector.errorcode import ER_DUP_ENTRY

from database import get_connection


@dataclass(frozen=True)
class Anuncio:
    titulo: str
    precio: Decimal
    descripcion: str | None
    id_colonia: int
    recamaras: int | None
    banos: int | None
    cajones: int | None
    superficie: Decimal | None
    fuente: str
    id_externo: str
    url_original: str
    fotos: list[str]
    latitud: Decimal | None
    longitud: Decimal | None

    @property
    def origen(self) -> tuple[str, str]:
        return self.fuente, self.id_externo.casefold()


def _normalizar(texto: str) -> str:
    return " ".join(texto.split())


def _clave(texto: str) -> str:
    caracteres = unicodedata.normalize("NFKD", texto.casefold())
    return _normalizar("".join(c for c in caracteres if not unicodedata.combining(c)))


def _buscar_vendedor(cursor, correo: str) -> int:
    cursor.execute(
        """SELECT u.id_usuario, t.tipo
           FROM usuarios u LEFT JOIN tipos_usuario t ON t.id_tipo_usuario = u.id_tipo_usuario
           WHERE u.correo = %s""",
        (correo,),
    )
    usuarios = cursor.fetchall()
    if not usuarios:
        raise click.ClickException("No existe un usuario con el correo vendedor indicado.")
    if len(usuarios) != 1 or _clave(usuarios[0]["tipo"] or "") != "vendedor":
        raise click.ClickException("El correo debe identificar de forma única a un usuario con rol Vendedor.")
    return usuarios[0]["id_usuario"]


def _catalogo_postal(cursor) -> dict[str, set[tuple[int, str]]]:
    cursor.execute(
        """SELECT c.id_colonia, c.nombre, cp.numero
           FROM colonias c INNER JOIN codigos_postales cp ON cp.id_codigo_postal = c.id_codigo_postal"""
    )
    catalogo = {}
    for colonia in cursor.fetchall():
        if colonia["nombre"] and re.fullmatch(r"[0-9]{5}", (colonia["numero"] or "").strip()):
            catalogo.setdefault(_clave(colonia["nombre"]), set()).add(
                (colonia["id_colonia"], colonia["numero"].strip())
            )
    return catalogo


def _resolver_colonia(ubicacion: str, catalogo: dict) -> int:
    zonas_generales = {"queretaro", "santiago de queretaro", "qro", "qro.", "mexico"}
    nombres = {_clave(parte) for parte in ubicacion.split(",")} - zonas_generales
    coincidencias = {col for nombre in nombres for col in catalogo.get(nombre, ())}
    if not coincidencias:
        raise ValueError("Sin coincidencia de colonia con código postal en el catálogo.")
    if len(coincidencias) != 1:
        raise ValueError("Colonia ambigua en el catálogo postal.")
    return next(iter(coincidencias))[0]


def _importe(texto: str, etiqueta: str, maximo: str) -> Decimal:
    limpio = re.sub(r"(?i)MXN|\$", "", texto).strip()
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?", limpio):
        raise ValueError(f"{etiqueta} inválido. Usa un número positivo con hasta dos decimales.")
    valor = Decimal(limpio.replace(",", ""))
    if not 0 < valor <= Decimal(maximo):
        raise ValueError(f"{etiqueta} fuera del rango admitido.")
    return valor


def _entero(texto: str, etiqueta: str) -> int | None:
    if not texto.strip():
        return None
    limpio = texto.strip()
    if not re.fullmatch(r"[0-9]{1,3}", limpio) or int(limpio) > 255:
        raise ValueError(f"{etiqueta} debe ser un entero entre 0 y 255.")
    return int(limpio)


def _url(texto: str, etiqueta: str) -> tuple[str, str]:
    try:
        parsed = urlsplit(texto)
        host = parsed.hostname
        if (len(texto) > 512 or re.search(r"[\s\x00-\x1f\x7f\\]", texto)
                or parsed.scheme not in ("https", "http") or not host or parsed.username or parsed.password):
            raise ValueError()
        return host, parsed.path
    except ValueError:
        raise ValueError(f"URL inválida en {etiqueta}.") from None


# Campos verificados en el Output del actor. El archivo de reimportación
# omite seller y otros campos ajenos a la publicación.
CAMPOS_APIFY = (
    "id", "url", "title", "listingType", "price", "currency", "bedrooms", "bathrooms",
    "builtAreaM2", "parkingSpots", "location", "image", "source", "description", "latitude", "longitude",
)
CORREO_EN_TEXTO = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", re.IGNORECASE)
TELEFONO_EN_TEXTO = re.compile(
    r"(?<!\w)(?:\+?52[ .-]*)?(?:\(?[0-9]{2}\)?[ .-]*[0-9]{4}|"
    r"\(?[0-9]{3}\)?[ .-]*[0-9]{3})[ .-]*[0-9]{4}(?!\w)"
)
LINEA_PRIVADA = re.compile(
    r"^[ \t]*(?:tel[eé]fono|celular|whatsapp|contacto|correo(?: electr[oó]nico)?|vendedor|"
    r"direcci[oó]n(?: exacta)?|domicilio|calle(?: y n[uú]mero)?|n[uú]mero exterior|"
    r"coordenadas|latitud|longitud)[ \t]*:[^\r\n]*", re.IGNORECASE | re.MULTILINE,
)


def _limpiar_resultado(fila):
    if not isinstance(fila, dict):
        return None
    anuncio = {}
    for campo in CAMPOS_APIFY:
        valor = fila.get(campo)
        anuncio[campo] = valor if type(valor) in (str, int) or isinstance(valor, float) and math.isfinite(valor) else None
    vendedor = fila.get("seller")
    for campo in ("title", "description", "location"):
        if isinstance(anuncio[campo], str):
            texto = LINEA_PRIVADA.sub("", anuncio[campo])
            texto = CORREO_EN_TEXTO.sub("", TELEFONO_EN_TEXTO.sub("", texto))
            if isinstance(vendedor, str) and len(vendedor.strip()) >= 3:
                texto = re.sub(rf"(?<!\w){re.escape(vendedor.strip())}(?!\w)", "", texto, flags=re.IGNORECASE)
            anuncio[campo] = texto.strip()
    for campo in ("url", "image"):
        if isinstance(anuncio[campo], str):
            # Los enlaces de la muestra no usan parámetros. Elimina consultas y fragmentos de rastreo.
            anuncio[campo] = re.split(r"[?#]", anuncio[campo], maxsplit=1)[0].strip()
    return anuncio


def _coordenadas(datos: dict) -> tuple[Decimal | None, Decimal | None]:
    try:
        latitud = Decimal(str(datos["latitude"]))
        longitud = Decimal(str(datos["longitude"]))
        if latitud.is_finite() and longitud.is_finite() and abs(latitud) <= 90 and abs(longitud) <= 180:
            precision = Decimal("0.0000001")
            return latitud.quantize(precision), longitud.quantize(precision)
    except InvalidOperation:
        pass
    return None, None


def _validar(datos, catalogo: dict) -> Anuncio:
    if not isinstance(datos, dict):
        raise ValueError("El resultado del actor no es un objeto.")

    def texto(campo):
        return datos[campo].strip() if isinstance(datos[campo], str) else ""

    if _clave(texto("listingType")) != "departamento en renta":
        raise ValueError("El resultado no está identificado como departamento en renta.")
    if texto("currency").upper() != "MXN":
        raise ValueError("La moneda del precio debe ser MXN.")
    id_colonia = _resolver_colonia(texto("location"), catalogo)
    titulo = _normalizar(texto("title"))
    if not titulo or len(titulo) > 120:
        raise ValueError("El título debe tener entre 1 y 120 caracteres.")
    precio = _importe(str(datos["price"]), "Precio", "99999999.99")
    superficie = datos["builtAreaM2"]
    fuente, externo, original = texto("source").lower(), texto("id"), texto("url")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,119}", fuente):
        raise ValueError("Fuente ausente o inválida.")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", externo):
        raise ValueError("ID externo ausente o inválido.")
    _url(original, "anuncio original")
    imagen = texto("image")
    if imagen or datos["image"] is not None and not isinstance(datos["image"], str):
        _url(imagen, "foto")
    latitud, longitud = _coordenadas(datos)

    def conteo(campo, etiqueta):
        valor = datos[campo]
        return _entero(str(valor) if valor is not None else "", etiqueta)

    return Anuncio(
        titulo, precio, texto("description") or None, id_colonia,
        conteo("bedrooms", "Recámaras"), conteo("bathrooms", "Baños"), conteo("parkingSpots", "Cajones"),
        _importe(str(superficie), "Superficie", "999999.99") if superficie is not None else None,
        fuente, externo, original, [imagen] if imagen else [], latitud, longitud,
    )


def _ya_existe_origen(cursor, anuncio: Anuncio) -> bool:
    cursor.execute(
        "SELECT 1 FROM publicaciones WHERE fuente = %s AND id_externo = %s LIMIT 1",
        (anuncio.fuente, anuncio.id_externo),
    )
    return cursor.fetchone() is not None


def _insertar(cursor, anuncio: Anuncio, vendedor: int, tipo: int, tiene_coordenadas: bool) -> None:
    campos = "precio, id_colonia, id_tipo_inmueble, recamaras, banos, estacionamientos, superficie_construida"
    parametros = (anuncio.precio, anuncio.id_colonia, tipo, anuncio.recamaras, anuncio.banos,
                  anuncio.cajones, anuncio.superficie)
    if tiene_coordenadas:
        campos += ", latitud, longitud"
        parametros += (anuncio.latitud, anuncio.longitud)
    marcas = ", ".join(["%s"] * len(parametros))
    cursor.execute(f"INSERT INTO inmuebles ({campos}) VALUES ({marcas})", parametros)
    inmueble = cursor.lastrowid
    cursor.execute(
        """INSERT INTO publicaciones (id_inmueble, titulo, descripcion, activa, fuente, id_externo, url_original)
           VALUES (%s, %s, %s, 1, %s, %s, %s)""",
        (inmueble, anuncio.titulo, anuncio.descripcion, anuncio.fuente, anuncio.id_externo, anuncio.url_original),
    )
    cursor.execute(
        "INSERT INTO publicaciones_usuario (id_usuario, id_publicacion) VALUES (%s, %s)",
        (vendedor, cursor.lastrowid),
    )
    if anuncio.fotos:
        cursor.executemany(
            "INSERT INTO fotos_inmueble (id_inmueble, url, orden, es_principal) VALUES (%s, %s, %s, %s)",
            [(inmueble, url, orden, orden == 1) for orden, url in enumerate(anuncio.fotos, 1)],
        )


def _columnas(cursor, tabla: str) -> set[str]:
    cursor.execute(
        "SELECT column_name AS nombre FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = %s",
        (tabla,),
    )
    return {columna["nombre"] for columna in cursor.fetchall()}


def _verificar_esquema(cursor, simular: bool) -> tuple[bool, bool]:
    tiene_origen = {"fuente", "id_externo", "url_original"} <= _columnas(cursor, "publicaciones")
    columnas_inmueble = _columnas(cursor, "inmuebles")
    tiene_coordenadas = {"latitud", "longitud"} <= columnas_inmueble
    if not simular:
        if not {"recamaras", "banos", "estacionamientos", "superficie_construida"} <= columnas_inmueble:
            raise click.ClickException("Aplica la migración 007 antes de importar.")
        if not {"orden", "es_principal"} <= _columnas(cursor, "fotos_inmueble"):
            raise click.ClickException("Aplica la migración 009 antes de importar.")
        if not tiene_origen or not tiene_coordenadas:
            raise click.ClickException("Aplica las migraciones 010 y 011 antes de importar.")
    return tiene_origen, tiene_coordenadas


def _importar(filas: list, correo: str, simular: bool) -> tuple[Counter, list[tuple[int, dict | None, str]]]:
    conteo = Counter()
    errores = []
    vistos_origen = set()
    with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
        if simular:
            conn.start_transaction(readonly=True)
        vendedor = _buscar_vendedor(cursor, correo)
        catalogo = _catalogo_postal(cursor)
        cursor.execute("SELECT id_tipo_inmueble FROM tipos_inmueble WHERE tipo = %s", ("Departamento",))
        tipos = cursor.fetchall()
        if len(tipos) != 1:
            raise click.ClickException("El catálogo debe tener un único tipo de inmueble Departamento.")
        tipo = tipos[0]["id_tipo_inmueble"]
        tiene_origen, tiene_coordenadas = _verificar_esquema(cursor, simular)
        if not tiene_origen:
            click.echo("La migración 010 está pendiente. Se compararán IDs externos entre resultados de Apify.")
        if not simular:
            conn.commit()

        for numero, fila in enumerate(filas, 1):
            try:
                anuncio = _validar(fila, catalogo)
            except ValueError as error:
                errores.append((numero, fila, str(error)))
                continue

            if anuncio.origen in vistos_origen:
                conteo["omitidas"] += 1
                continue

            try:
                if not simular:
                    conn.start_transaction()
                if tiene_origen and _ya_existe_origen(cursor, anuncio):
                    if not simular:
                        conn.rollback()
                    conteo["omitidas"] += 1
                    continue
                if not simular:
                    _insertar(cursor, anuncio, vendedor, tipo, tiene_coordenadas)
                    conn.commit()
            except mysql.connector.Error as error:
                if simular:
                    raise
                conn.rollback()
                if error.errno == ER_DUP_ENTRY and "uq_publicaciones_origen" in error.msg:
                    conteo["omitidas"] += 1
                else:
                    errores.append((numero, fila, f"MySQL rechazó la fila (código {error.errno})."))
                continue

            conteo["creadas"] += 1
            if not tiene_coordenadas or anuncio.latitud is None:
                conteo["sin_coordenadas"] += 1
            vistos_origen.add(anuncio.origen)
    return conteo, errores


API_APIFY = "https://api.apify.com/v2"


class _SinRedireccion(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # La credencial solo se entrega al recurso de Apify solicitado.
        return None


def _solicitar_apify(ruta: str, token: str, limite: float, entrada: dict | None = None):
    restante = limite - monotonic()
    if restante <= 0:
        raise click.ClickException("Se agotó el tiempo de espera de Apify.")
    cuerpo = json.dumps(entrada).encode() if entrada is not None else None
    solicitud = Request(API_APIFY + ruta, data=cuerpo, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json",
    })
    try:
        with build_opener(_SinRedireccion()).open(solicitud, timeout=min(20, restante)) as respuesta:
            return json.load(respuesta)
    except HTTPError as error:
        try:
            tipo = json.loads(error.read(64 * 1024)).get("error", {}).get("type", "")
        except (ValueError, AttributeError, OSError):
            tipo = ""
        finally:
            error.close()
        if not isinstance(tipo, str):
            tipo = ""
        if error.code == 401:
            mensaje = "Apify rechazó el token. Revisa APIFY_TOKEN."
        elif error.code == 402 or tipo in {"insufficient-credits", "platform-limit-exceeded", "actor-run-spend-limit-exceeded"}:
            mensaje = "Apify rechazó la corrida por saldo o límite de consumo."
        elif error.code == 403:
            mensaje = "Apify denegó el acceso al actor. Revisa los permisos de la cuenta."
        elif error.code == 429:
            mensaje = "Apify alcanzó un límite de peticiones o consumo. Revisa tu cuenta."
        else:
            mensaje = f"Apify rechazó la operación (HTTP {error.code})."
        raise click.ClickException(mensaje) from None
    except TimeoutError:
        raise click.ClickException("Se agotó el tiempo de espera de Apify.") from None
    except URLError as error:
        mensaje = ("Se agotó el tiempo de espera de Apify." if isinstance(error.reason, TimeoutError)
                   else "No se pudo conectar con Apify.")
        raise click.ClickException(mensaje) from None
    except (ValueError, OSError):
        raise click.ClickException("Apify devolvió una respuesta que no se pudo leer.") from None


def _datos_corrida(respuesta) -> dict:
    if not isinstance(respuesta, dict) or not isinstance(respuesta.get("data"), dict):
        raise click.ClickException("Apify devolvió datos de corrida inválidos.")
    return respuesta["data"]


def _id_apify(dato) -> str:
    if not isinstance(dato, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", dato):
        raise click.ClickException("Apify omitió un identificador válido de corrida o dataset.")
    return dato


def _ejecutar_actor(token: str, actor: str, entrada: dict, segundos: int) -> list:
    identificador = quote(actor.replace("/", "~"), safe="~")
    maximo = entrada["maxItems"]
    limite = monotonic() + segundos
    opciones = urlencode({"timeout": segundos, "maxItems": maximo})
    corrida = _datos_corrida(_solicitar_apify(f"/acts/{identificador}/runs?{opciones}", token, limite, entrada))
    id_corrida = _id_apify(corrida.get("id"))
    while corrida.get("status") in {"READY", "RUNNING", "TIMING-OUT", "ABORTING"}:
        sleep(max(0, min(2, limite - monotonic())))
        corrida = _datos_corrida(_solicitar_apify(f"/actor-runs/{id_corrida}", token, limite))
    if corrida.get("status") == "TIMED-OUT":
        raise click.ClickException("La corrida de Apify agotó el tiempo configurado.")
    if corrida.get("status") != "SUCCEEDED":
        raise click.ClickException("La corrida de Apify falló o fue cancelada. Revisa su estado en la consola de Apify.")

    dataset = _id_apify(corrida.get("defaultDatasetId"))
    filas = _solicitar_apify(f"/datasets/{dataset}/items?format=json&limit={maximo}", token, limite)
    if not isinstance(filas, list):
        raise click.ClickException("Apify devolvió un dataset con formato inesperado.")
    return filas[:maximo]


def _entero_entorno(nombre: str, defecto: int) -> int:
    try:
        valor = int(os.getenv(nombre, str(defecto)).strip())
        if valor <= 0:
            raise ValueError()
        return valor
    except ValueError:
        raise click.ClickException(f"{nombre} debe ser un entero positivo.") from None


def _slug(texto: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", _clave(texto)).strip("-")
    if not slug:
        raise click.ClickException("Indica un estado y una ciudad válidos.")
    return slug


@click.command("importar-apify")
@click.option("--estado", default="Querétaro", show_default=True)
@click.option("--ciudad", default="Querétaro", show_default=True)
@click.option("--max", "maximo", type=click.IntRange(min=1), help="Máximo de anuncios. Por defecto, hasta 20.")
@click.option("--vendedor-correo", required=True, help="Correo de una cuenta Vendedor existente.")
@click.option("--simular", is_flag=True, help="Valida resultados sin escribir en MySQL.")
@click.option("--detalle", is_flag=True, help="Pide al actor información adicional por anuncio.")
@click.option("--desde-archivo", type=click.Path(exists=True, dir_okay=False, path_type=Path), help="Lee JSON sin llamar a Apify.")
def importar_apify(estado, ciudad, maximo, vendedor_correo, simular, detalle, desde_archivo):
    """Importa departamentos en renta desde Apify o desde su Output en JSON."""
    tope = _entero_entorno("APIFY_MAX_ANUNCIOS", 50)
    maximo = maximo if maximo is not None else min(20, tope)
    if maximo > tope:
        raise click.ClickException(f"--max no puede superar APIFY_MAX_ANUNCIOS ({tope}).")
    vendedor_correo = vendedor_correo.strip()
    reporte = Path("errores_importacion.csv")
    archivo_corrida = Path("apify_ultima_corrida.json")
    if desde_archivo and desde_archivo.resolve() == reporte.resolve():
        raise click.ClickException("El archivo de entrada debe ser distinto al reporte de errores.")

    try:
        if desde_archivo:
            with desde_archivo.open(encoding="utf-8-sig") as archivo:
                resultados = json.load(archivo)
            if not isinstance(resultados, list):
                raise click.ClickException("El archivo debe contener el arreglo JSON de Output del actor.")
        else:
            token = os.getenv("APIFY_TOKEN", "").strip()
            actor = os.getenv("APIFY_ACTOR_ID", "").strip()
            if not token or not actor:
                raise click.ClickException("Configura APIFY_TOKEN y APIFY_ACTOR_ID en el entorno.")
            if not re.fullmatch(r"[A-Za-z0-9_-]+(?:[/~][A-Za-z0-9_-]+)?", actor):
                raise click.ClickException("APIFY_ACTOR_ID debe ser un ID o un nombre usuario/actor válido.")
            entrada = {"sources": ["mercadolibre"], "operation": "renta", "propertyType": "departamentos", "state": _slug(estado),
                       "city": _slug(ciudad), "maxItems": maximo, "fetchDetails": detalle}
            segundos = _entero_entorno("APIFY_TIMEOUT_SECONDS", 180)
            with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
                _buscar_vendedor(cursor, vendedor_correo)
                if not simular:
                    _verificar_esquema(cursor, simular)
            if simular:
                click.confirm("La simulación ejecutará el actor en Apify y puede gastar saldo. ¿Continuar?", abort=True)
            resultados = _ejecutar_actor(token, actor, entrada, segundos)

        if not resultados:
            raise click.ClickException("El Output está vacío. No hay anuncios para procesar.")
        filas = [_limpiar_resultado(fila) for fila in resultados[:maximo]]
        if not desde_archivo:
            # El historial local contiene solo los campos importables, sin datos del vendedor.
            with NamedTemporaryFile("w", dir=archivo_corrida.parent, encoding="utf-8", delete=False) as salida:
                temporal = Path(salida.name)
                try:
                    json.dump(filas, salida, ensure_ascii=False, indent=2, allow_nan=False)
                    salida.close()
                    temporal.replace(archivo_corrida)
                finally:
                    temporal.unlink(missing_ok=True)
            click.echo(f"Output guardado en {archivo_corrida}.")

        with reporte.open("w", encoding="utf-8-sig", newline="") as salida:
            conteo, errores = _importar(filas, vendedor_correo, simular)
            escritor = csv.writer(salida)
            escritor.writerow(["anuncio", "motivo", "datos_importables"])
            for numero, fila, motivo in errores:
                escritor.writerow([numero, motivo, json.dumps(fila, ensure_ascii=False)])
                click.echo(f"Anuncio {numero}: {motivo}")
    except (OSError, UnicodeError, ValueError):
        raise click.ClickException("No se pudo leer el JSON o guardar los archivos del importador.") from None
    except mysql.connector.Error as error:
        raise click.ClickException(f"No se pudo consultar la base de RENTIFY (código {error.errno}).") from None

    creados = "se crearían" if simular else "creados"
    click.echo(f"{'Simulación' if simular else 'Importación'}: {conteo['creadas']} {creados}, "
               f"{conteo['omitidas']} omitidos por duplicado, {len(errores)} con error.")
    click.echo(f"Sin coordenadas válidas entre los anuncios nuevos: {conteo['sin_coordenadas']}. "
               "Esos anuncios se muestran en el catálogo sin pin.")
    for motivo, cantidad in Counter(motivo for _, _, motivo in errores).most_common():
        click.echo(f"  {cantidad} — {motivo}")
    click.echo(f"Reporte: {reporte}")

import hmac
import os
import re
import secrets
import uuid
import warnings
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import wraps
from io import BytesIO
from time import time
from urllib.parse import urlencode

import mysql.connector
from PIL import Image, UnidentifiedImageError
from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.security import check_password_hash, generate_password_hash

from config import GEOAPIFY_PUBLIC_API_KEY, MAX_IMAGE_BYTES, SECRET_KEY, UPLOAD_FOLDER, UPLOAD_SUBDIR
from correo import enviar_correo_consulta
from database import get_connection
from importar_apify import importar_apify
from ubicacion_postal import LIMITES_MAPA, CentroPostalNoDisponible, centro_en_area, centro_postal, leer_area_mapa

app = Flask(__name__)
app.cli.add_command(importar_apify)
app.secret_key = SECRET_KEY
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = (
    os.getenv("SESSION_COOKIE_SECURE", "").strip().lower() in {"1", "true", "yes"}
)
app.config["MAX_CONTENT_LENGTH"] = MAX_IMAGE_BYTES + 1024 * 1024  # Margen para campos del form

ROL_CLIENTE = 1
ROL_VENDEDOR = 2
VENTANA_CONSULTAS = 15 * 60

DEFAULT_IMAGE_REL = "img/departamento-default.svg"
ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
DETALLES_INMUEBLE = {
    "recamaras": ("Recámaras", "0", "255", "1"),
    "banos": ("Baños", "0", "255", "0.5"),
    "estacionamientos": ("Cajones de estacionamiento", "0", "255", "1"),
    "superficie_construida": ("Superficie construida (m²)", "0.01", "999999.99", "0.01"),
}
ORDENES_CATALOGO = {
    "recientes": ("Más recientes", "p.id_publicacion DESC"),
    "precio_asc": ("Precio de menor a mayor", "i.precio IS NULL, i.precio ASC, p.id_publicacion DESC"),
    "precio_desc": ("Precio de mayor a menor", "i.precio DESC, p.id_publicacion DESC"),
    "superficie_desc": ("Mayor superficie", "i.superficie_construida DESC, p.id_publicacion DESC"),
}
MOTIVOS_BAJA = {
    "rentado_rentify": "Ya se rentó (por Rentify)",
    "rentado_otro_medio": "Ya se rentó (por otro medio)",
    "retiro_propietario": "El propietario decidió retirarla del mercado",
    "remodelacion": "Voy a hacer remodelaciones o reparaciones",
    "problemas_legales": "Problemas legales o documentales",
    "contrato_vencido": "Venció mi contrato con la inmobiliaria",
    "cambio_uso": "Cambio de uso del inmueble",
    "otro": "Otro",
}


# ─────────────────────────────────────────────
#  UTILIDADES DE SEGURIDAD Y VALIDACIÓN
# ─────────────────────────────────────────────
def get_csrf_token() -> str:
    """Obtiene o genera el token CSRF ligado a la sesión actual."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


@app.before_request
def validate_csrf():
    """Valida el token CSRF en todas las peticiones POST."""
    if request.method != "POST":
        return None
    session_token = session.get("_csrf_token")
    form_token = request.form.get("csrf_token", "")
    if request.endpoint == "crear_consulta":
        form_token = request.headers.get("X-CSRF-Token") or form_token
    if not session_token or not form_token or not hmac.compare_digest(session_token.encode(), form_token.encode()):
        if request.endpoint in ("cambiar_estatus_publicacion", "crear_consulta") or (
            request.endpoint in ("agregar_favorito", "quitar_favorito")
            and request.accept_mimetypes.best == "application/json"
        ):
            return jsonify(error="La sesión del formulario expiró. Vuelve a iniciar sesión."), 403
        flash("La sesión del formulario expiró o no es válida. Inténtalo de nuevo.", "error")
        return redirect(request.referrer or url_for("inicio"), code=303)
    return None


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_error):
    if request.endpoint == "crear_consulta":
        return jsonify(error="La consulta excede el tamaño permitido."), 413
    flash("La fotografía supera el tamaño máximo permitido (5 MB).", "error")
    return redirect(request.referrer or url_for("publicar"))


def _is_password_hashed(stored: str) -> bool:
    return stored.startswith("scrypt:") or stored.startswith("pbkdf2:")


def _verify_password(stored: str | None, candidate: str) -> bool:
    if not stored:
        return False
    if _is_password_hashed(stored):
        return check_password_hash(stored, candidate)
    return hmac.compare_digest(stored, candidate)


def _calculate_age(born: date, today: date | None = None) -> int:
    today = today or date.today()
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def _lock_user_email_changes(cursor) -> None:
    # The schema has no unique email index. Serialize registration and profile edits.
    # MySQL releases this lock when the request closes its connection.
    cursor.execute("SELECT GET_LOCK(SHA2(CONCAT(DATABASE(), ':usuarios:correo'), 256), 5) AS acquired")
    if cursor.fetchone()["acquired"] != 1:
        raise mysql.connector.Error("Could not lock user email changes")


def _detect_image_extension(data: bytes) -> str | None:
    """Detecta la extensión real de imagen por firma binaria (JPEG, PNG o WEBP)."""
    if len(data) < 12:
        return None
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def _is_valid_image(data: bytes, detected_ext: str) -> bool:
    """Comprueba que Pillow pueda verificar y decodificar la imagen."""
    expected_types = {
        "jpg": ("JPEG", "image/jpeg"),
        "png": ("PNG", "image/png"),
        "webp": ("WEBP", "image/webp"),
    }
    if detected_ext not in expected_types:
        return False
    expected_format, expected_mime = expected_types[detected_ext]

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)

            with Image.open(BytesIO(data)) as image:
                if image.format != expected_format or Image.MIME.get(image.format) != expected_mime:
                    return False
                image.verify()

            # verify() requiere volver a abrir la imagen para decodificarla.
            with Image.open(BytesIO(data)) as image:
                if image.format != expected_format:
                    return False
                image.load()

    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        return False

    return True


def _resolve_foto_url(foto_url: str | None) -> str:
    """Devuelve una URL válida para mostrar la foto o una imagen local de respaldo."""
    if foto_url:
        cleaned = foto_url.strip()
        if cleaned.startswith("http://") or cleaned.startswith("https://"):
            return cleaned
        rel = cleaned.lstrip("/")
        if rel.startswith("static/"):
            rel = rel[len("static/"):]
        static_path = os.path.join(app.static_folder, *rel.split("/"))
        if os.path.isfile(static_path):
            return url_for("static", filename=rel)
    return url_for("static", filename=DEFAULT_IMAGE_REL)


def _save_uploaded_image(image_bytes: bytes, ext: str) -> tuple[str, str]:
    """Guarda la imagen validada con nombre UUID generado por el servidor."""
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    server_filename = f"{uuid.uuid4().hex}.{ext}"
    saved_path = os.path.join(UPLOAD_FOLDER, server_filename)
    foto_db_url = f"{UPLOAD_SUBDIR}/{server_filename}"
    with open(saved_path, "wb") as f_out:
        f_out.write(image_bytes)
    return saved_path, foto_db_url


def _remove_uploaded_file_if_local(foto_url: str | None) -> None:
    """Elimina una foto local dentro de UPLOAD_FOLDER sin afectar otros recursos."""
    if not foto_url:
        return
    rel = foto_url.strip().lstrip("/")
    if not rel.startswith(f"{UPLOAD_SUBDIR}/"):
        return
    filename = os.path.basename(rel)
    if not filename:
        return
    candidate = os.path.abspath(os.path.join(UPLOAD_FOLDER, filename))
    upload_root = os.path.abspath(UPLOAD_FOLDER)
    if os.path.commonpath([candidate, upload_root]) == upload_root and os.path.isfile(candidate):
        try:
            os.remove(candidate)
        except OSError:
            pass


def _parse_positive_decimal(raw: str, max_value: Decimal = Decimal("99999999.99")) -> Decimal | None:
    """Valida un monto decimal positivo compatible con DECIMAL(10,2)."""
    text = raw.strip().replace(",", "")
    if not text:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= Decimal("0") or value > max_value:
        return None
    exponent = value.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        return None
    return value.quantize(Decimal("0.01"))


def _parse_optional_nonnegative_decimal(raw: str) -> Decimal | None:
    text = raw.strip().replace(",", "")
    if not text:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    if not value.is_finite() or value < Decimal("0") or value > Decimal("99999999.99"):
        return None
    return value.quantize(Decimal("0.01"))


def _texto_sin_ubicacion_exacta(texto: str | None) -> str:
    return re.sub(
        r"^[ \t]*(?:direcci[oó]n(?: exacta)?|domicilio|calle(?: y n[uú]mero)?|n[uú]mero exterior|"
        r"coordenadas|latitud|longitud)[ \t]*:[^\r\n]*(?:\r?\n|$)",
        "",
        texto or "",
        flags=re.IGNORECASE | re.MULTILINE,
    ).strip()


def _load_interest_catalog(cursor) -> list[dict]:
    cursor.execute(
        "SELECT id_tipo_interes, tipo FROM tipos_interes ORDER BY tipo ASC, id_tipo_interes ASC"
    )
    return cursor.fetchall()


def _load_user_preferences(cursor, id_usuario: int) -> list[dict]:
    """Preferencias guardadas del usuario (sin duplicados), con el nombre del tipo de interés."""
    cursor.execute(
        """SELECT DISTINCT ti.id_tipo_interes, ti.tipo
           FROM intereses_usuario iu
           INNER JOIN tipos_interes ti ON iu.id_tipo_interes = ti.id_tipo_interes
           WHERE iu.id_usuario = %s
           ORDER BY ti.tipo ASC, ti.id_tipo_interes ASC""",
        (id_usuario,),
    )
    return cursor.fetchall()


# ─────────────────────────────────────────────
#  DECORADORES DE SESIÓN Y ROL
# ─────────────────────────────────────────────
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "id_usuario" not in session:
            flash("Debes iniciar sesión para acceder a esta página.", "error")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated


def _get_safe_redirect_url(default_endpoint: str) -> str:
    """Permite redirigir solo a rutas locales seguras del mismo sitio."""
    target = request.form.get("next", "").strip()
    if target.startswith("/") and not target.startswith("//") and not re.search(r"[\\\x00-\x20\x7f]", target):
        return target
    return url_for(default_endpoint)


def role_required(*allowed_roles: int, message: str | None = None):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if "id_usuario" not in session:
                flash("Debes iniciar sesión para acceder a esta página.", "error")
                return redirect(url_for("login"))
            if session.get("id_tipo_usuario") not in allowed_roles:
                default_msg = (
                    "Solo las cuentas de cliente pueden acceder a esta sección."
                    if allowed_roles == (ROL_CLIENTE,)
                    else "Solo las cuentas de vendedor pueden acceder a esta sección."
                )
                return (
                    render_template(
                        "error_estado.html",
                        titulo="Acceso no permitido",
                        mensaje=message or default_msg,
                        destino_url=url_for("inicio"),
                        destino_texto="Inicio",
                    ),
                    403,
                )
            return f(*args, **kwargs)
        return decorated
    return decorator


# ─────────────────────────────────────────────
#  CONSULTAS Y VALIDACIÓN COMPARTIDA DE INMUEBLES
# ─────────────────────────────────────────────
def _load_colonias(cursor) -> list[dict]:
    cursor.execute(
        """SELECT c.id_colonia, c.nombre, cp.numero AS codigo_postal
           FROM colonias c
           INNER JOIN codigos_postales cp ON c.id_codigo_postal = cp.id_codigo_postal
           ORDER BY c.nombre ASC"""
    )
    return cursor.fetchall()


def _load_publish_catalogs(cursor) -> dict:
    colonias = _load_colonias(cursor)
    cursor.execute(
        "SELECT id_tipo_inmueble, tipo FROM tipos_inmueble ORDER BY id_tipo_inmueble ASC"
    )
    tipos_inmueble = cursor.fetchall()
    cursor.execute(
        "SELECT id_tipo_interes, tipo FROM tipos_interes ORDER BY id_tipo_interes ASC"
    )
    tipos_interes = cursor.fetchall()
    cursor.execute(
        "SELECT id_existencia_interes, estado FROM existencias_interes ORDER BY id_existencia_interes ASC"
    )
    existencias_interes = cursor.fetchall()
    return {
        "colonias": colonias,
        "tipos_inmueble": tipos_inmueble,
        "tipos_interes": tipos_interes,
        "existencias_interes": existencias_interes,
        "detalles_inmueble": DETALLES_INMUEBLE,
    }


def _enrich_publications(cursor, publicaciones: list[dict]) -> list[dict]:
    """Agrega URL resuelta de imagen y lista de características a cada publicación."""
    if not publicaciones:
        return publicaciones

    inmueble_ids = list({pub["id_inmueble"] for pub in publicaciones})
    placeholders = ", ".join(["%s"] * len(inmueble_ids))
    cursor.execute(
        f"""SELECT ii.id_inmueble, ii.id_tipo_interes, ii.id_existencia_interes,
                   ti.tipo AS nombre, ei.estado
            FROM intereses_inmueble ii
            INNER JOIN tipos_interes ti ON ii.id_tipo_interes = ti.id_tipo_interes
            INNER JOIN existencias_interes ei ON ii.id_existencia_interes = ei.id_existencia_interes
            WHERE ii.id_inmueble IN ({placeholders})
            ORDER BY ti.id_tipo_interes ASC""",
        tuple(inmueble_ids),
    )
    features_by_inmueble: dict[int, list[dict]] = {}
    for row in cursor.fetchall():
        features_by_inmueble.setdefault(row["id_inmueble"], []).append(row)

    for pub in publicaciones:
        pub["titulo"] = _texto_sin_ubicacion_exacta(pub["titulo"])
        pub["descripcion"] = _texto_sin_ubicacion_exacta(pub["descripcion"])
        pub["imagen_url"] = _resolve_foto_url(pub.get("foto_url"))
        pub["caracteristicas"] = features_by_inmueble.get(pub["id_inmueble"], [])
        pub["caracteristicas_si"] = [
            c["nombre"] for c in pub["caracteristicas"] if c["estado"] == "Sí"
        ]
    return publicaciones


def _validate_listing_form(catalogs: dict, require_photo: bool) -> tuple[dict, dict, list[str]]:
    """Valida datos de publicación/edición contra catálogos y límites de esquema."""
    titulo = _texto_sin_ubicacion_exacta(request.form.get("titulo"))
    id_tipo_raw = request.form.get("id_tipo_inmueble", "").strip()
    id_colonia_raw = request.form.get("id_colonia", "").strip()
    precio_raw = request.form.get("precio", "").strip()
    descripcion = _texto_sin_ubicacion_exacta(request.form.get("descripcion"))

    selected_intereses: dict[int, int] = {}
    raw_intereses_form: dict[int, str] = {}
    valid_tipos_interes = {row["id_tipo_interes"] for row in catalogs["tipos_interes"]}
    valid_existencias = {row["id_existencia_interes"] for row in catalogs["existencias_interes"]}

    errores = []
    detalles_raw, detalles = _leer_detalles_inmueble(request.form, errores)
    for tipo_id in valid_tipos_interes:
        val_raw = request.form.get(f"interes_{tipo_id}", "").strip()
        raw_intereses_form[tipo_id] = val_raw
        if val_raw:
            if not val_raw.isdigit() or int(val_raw) not in valid_existencias:
                errores.append("Se recibió una opción de característica no válida.")
            else:
                selected_intereses[tipo_id] = int(val_raw)

    form_data = {
        "titulo": titulo,
        "id_tipo_inmueble": id_tipo_raw,
        "id_colonia": id_colonia_raw,
        "precio": precio_raw,
        "descripcion": descripcion,
        "intereses": raw_intereses_form,
        "detalles": detalles_raw,
    }

    if not titulo or len(titulo) > 120:
        errores.append("El título del departamento es obligatorio (máximo 120 caracteres).")
    if not descripcion or len(descripcion) > 2000:
        errores.append("La descripción es obligatoria (máximo 2000 caracteres).")

    valid_tipos_inmueble = {row["id_tipo_inmueble"] for row in catalogs["tipos_inmueble"]}
    if not id_tipo_raw.isdigit() or int(id_tipo_raw) not in valid_tipos_inmueble:
        errores.append("Selecciona un tipo de inmueble válido del catálogo.")

    valid_colonias = {row["id_colonia"] for row in catalogs["colonias"]}
    if not id_colonia_raw.isdigit() or int(id_colonia_raw) not in valid_colonias:
        errores.append("Selecciona una colonia válida de Querétaro.")

    precio = _parse_positive_decimal(precio_raw)
    if precio is None:
        errores.append("Ingresa un precio mensual positivo en MXN con máximo 2 decimales.")

    foto = request.files.get("foto")
    has_new_photo = bool(foto and foto.filename and foto.filename.strip())
    image_bytes = b""
    detected_ext = None

    if require_photo and not has_new_photo:
        errores.append("Debes seleccionar una fotografía del departamento.")
    elif has_new_photo:
        ext_original = os.path.splitext(foto.filename)[1].lower().lstrip(".")
        if ext_original not in ALLOWED_IMAGE_EXTENSIONS:
            errores.append("Formato de imagen no permitido. Usa JPG, PNG o WEBP.")
        else:
            image_bytes = foto.stream.read(MAX_IMAGE_BYTES + 1)
            if len(image_bytes) == 0:
                errores.append("El archivo de imagen está vacío.")
            elif len(image_bytes) > MAX_IMAGE_BYTES:
                errores.append("La fotografía supera el límite máximo de 5 MB.")
            else:
                detected_ext = _detect_image_extension(image_bytes)
                expected_ext = "jpg" if ext_original == "jpeg" else ext_original

                if detected_ext is None:
                    errores.append("El archivo seleccionado no corresponde a una imagen válida (JPG, PNG o WEBP).")
                elif detected_ext != expected_ext:
                    errores.append("La extensión del archivo no coincide con el formato real de la imagen.")
                elif not _is_valid_image(image_bytes, detected_ext):
                    errores.append("La imagen está dañada o no se puede verificar correctamente.")


    payload = {
        "titulo": titulo,
        "descripcion": descripcion,
        "id_tipo_inmueble": int(id_tipo_raw) if id_tipo_raw.isdigit() else None,
        "id_colonia": int(id_colonia_raw) if id_colonia_raw.isdigit() else None,
        "precio": precio,
        "selected_intereses": selected_intereses,
        "detalles": detalles,
        "has_new_photo": has_new_photo,
        "image_bytes": image_bytes,
        "detected_ext": detected_ext,
    }
    return form_data, payload, errores


def _leer_detalles_inmueble(datos, errores: list[str], sufijo: str = "") -> tuple[dict, dict]:
    originales = {}
    valores = {}
    for campo, (etiqueta, minimo, maximo, paso) in DETALLES_INMUEBLE.items():
        texto = datos.get(f"{campo}{sufijo}", "").strip()
        originales[campo] = texto
        valores[campo] = None
        if not texto:
            continue
        if re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,2})?", texto):
            valor = Decimal(texto)
            if Decimal(minimo) <= valor <= Decimal(maximo) and valor % Decimal(paso) == 0:
                valores[campo] = valor
                continue
        errores.append(f"{etiqueta}: ingresa un valor entre {minimo} y {maximo}, en incrementos de {paso}.")
    return originales, valores


def _fetch_owned_publication(cursor, id_publicacion: int, id_usuario: int) -> tuple[str, dict | None]:
    """Verifica existencia y propiedad en publicaciones_usuario antes de editar o dar de baja."""
    cursor.execute(
        "SELECT id_publicacion FROM publicaciones WHERE id_publicacion = %s LIMIT 1",
        (id_publicacion,),
    )
    if cursor.fetchone() is None:
        return "not_found", None

    cursor.execute(
        """SELECT
               p.id_publicacion,
               p.titulo,
               p.descripcion,
               p.activa,
               p.fecha_publicacion,
               i.id_inmueble,
               i.precio,
               i.recamaras,
               i.banos,
               i.estacionamientos,
               i.superficie_construida,
               i.id_colonia,
               i.id_tipo_inmueble,
               (
                   SELECT f.url
                   FROM fotos_inmueble f
                   WHERE f.id_inmueble = i.id_inmueble
                   ORDER BY f.es_principal DESC, f.orden ASC, f.id_foto_inmueble ASC
                   LIMIT 1
               ) AS foto_url
           FROM publicaciones p
           INNER JOIN publicaciones_usuario pu ON pu.id_publicacion = p.id_publicacion
           INNER JOIN inmuebles i ON p.id_inmueble = i.id_inmueble
           WHERE p.id_publicacion = %s AND pu.id_usuario = %s
           LIMIT 1""",
        (id_publicacion, id_usuario),
    )
    pub = cursor.fetchone()
    if pub is None:
        return "forbidden", None
    return "ok", pub


# ─────────────────────────────────────────────
#  INICIO (CATÁLOGO ACTIVO Y FILTROS)
# ─────────────────────────────────────────────
def _favoritos_activos(cursor) -> set[int]:
    if session.get("id_tipo_usuario") != ROL_CLIENTE or "id_usuario" not in session:
        return set()
    cursor.execute(
        """SELECT f.id_publicacion FROM favoritos f
           INNER JOIN publicaciones p ON p.id_publicacion = f.id_publicacion
           WHERE f.id_usuario = %s AND p.activa = 1""",
        (session["id_usuario"],),
    )
    return {row["id_publicacion"] for row in cursor.fetchall()}


@app.template_global()
def total_favoritos_encabezado() -> int:
    try:
        with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
            return len(_favoritos_activos(cursor))
    except mysql.connector.Error:
        app.logger.exception("Error al cargar el contador de favoritos")
        return 0


@app.get("/api/centros-postales/<codigo>")
def api_centro_postal(codigo):
    if not re.fullmatch(r"[0-9]{5}", codigo):
        return jsonify(error="El código postal debe tener 5 dígitos."), 400
    try:
        with get_connection() as conn, conn.cursor() as cursor:
            cursor.execute("SELECT 1 FROM codigos_postales WHERE numero = %s LIMIT 1", (codigo,))
            if cursor.fetchone() is None:
                return jsonify(centro=None)
        return jsonify(centro=centro_postal(codigo))
    except (CentroPostalNoDisponible, mysql.connector.Error):
        return jsonify(error="No fue posible consultar la ubicación aproximada."), 503


@app.route("/")
@app.route("/api/publicaciones", endpoint="api_publicaciones", defaults={"formato": "json"})
def inicio(formato="html"):
    try:
        area_mapa = leer_area_mapa(request.args)
    except ValueError as error:
        if formato == "json":
            return jsonify(error=str(error)), 400
        flash(str(error), "error")
        area_mapa = None

    colonia_raw = request.args.get("id_colonia", "").strip()
    codigo_postal_raw = request.args.get("codigo_postal", "").strip()
    precio_min_raw = request.args.get("precio_min", "").strip()
    precio_max_raw = request.args.get("precio_max", "").strip()

    orden = request.args.get("orden", "")
    if orden not in ORDENES_CATALOGO:
        orden = "recientes"
    errores_detalles = []
    detalles_raw, detalles = _leer_detalles_inmueble(request.args, errores_detalles, "_min")
    for error in errores_detalles:
        flash(error, "error")

    id_colonia_filtro = int(colonia_raw) if re.fullmatch(r"[0-9]{1,10}", colonia_raw) else None
    codigo_postal = codigo_postal_raw if re.fullmatch(r"[0-9]{5}", codigo_postal_raw) else ""
    precio_min = _parse_optional_nonnegative_decimal(precio_min_raw) if precio_min_raw else None
    precio_max = _parse_optional_nonnegative_decimal(precio_max_raw) if precio_max_raw else None

    if codigo_postal_raw and not codigo_postal:
        flash("El código postal debe tener 5 dígitos.", "error")
    if precio_min_raw and precio_min is None:
        flash("El precio mínimo ingresado no es válido.", "error")
    if precio_max_raw and precio_max is None:
        flash("El precio máximo ingresado no es válido.", "error")
    if precio_min is not None and precio_max is not None and precio_min > precio_max:
        flash("El precio mínimo no puede ser mayor que el precio máximo.", "error")
        precio_min = None
        precio_max = None

    colonias = []
    publicaciones = []
    favoritos_ids: set[int] = set()
    tipos_interes = []
    amenidades = []

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        colonias = _load_colonias(cursor)
        if codigo_postal and id_colonia_filtro and not any(
            colonia["id_colonia"] == id_colonia_filtro and colonia["codigo_postal"] == codigo_postal
            for colonia in colonias
        ):
            id_colonia_filtro = None
        tipos_interes = _load_interest_catalog(cursor)
        amenidades_solicitadas = set(request.args.getlist("amenidad"))
        amenidades = [
            tipo["id_tipo_interes"] for tipo in tipos_interes
            if str(tipo["id_tipo_interes"]) in amenidades_solicitadas
        ]
        query = """
            SELECT
                p.id_publicacion,
                p.titulo,
                p.descripcion,
                p.fecha_publicacion,
                p.fuente,
                (p.fuente IS NULL OR (i.latitud IS NOT NULL AND i.longitud IS NOT NULL)) AS ubicacion_mapa,
                i.id_inmueble,
                i.precio,
                i.recamaras,
                i.banos,
                i.estacionamientos,
                i.superficie_construida,
                ti.tipo AS tipo_inmueble,
                col.id_colonia,
                col.nombre AS colonia,
                cp.numero AS codigo_postal,
                (
                    SELECT f.url
                    FROM fotos_inmueble f
                    WHERE f.id_inmueble = i.id_inmueble
                    ORDER BY f.es_principal DESC, f.orden ASC, f.id_foto_inmueble ASC
                    LIMIT 1
                ) AS foto_url
            FROM publicaciones p
            INNER JOIN inmuebles i ON p.id_inmueble = i.id_inmueble
            INNER JOIN colonias col ON i.id_colonia = col.id_colonia
            INNER JOIN codigos_postales cp ON col.id_codigo_postal = cp.id_codigo_postal
            INNER JOIN tipos_inmueble ti ON i.id_tipo_inmueble = ti.id_tipo_inmueble
            WHERE p.activa = 1
        """
        params = []
        if id_colonia_filtro:
            query += " AND i.id_colonia = %s"
            params.append(id_colonia_filtro)
        if codigo_postal:
            query += " AND cp.numero = %s"
            params.append(codigo_postal)
        if precio_min is not None:
            query += " AND i.precio >= %s"
            params.append(precio_min)
        if precio_max is not None:
            query += " AND i.precio <= %s"
            params.append(precio_max)
        for campo, valor in detalles.items():
            if valor is not None:
                query += f" AND i.{campo} >= %s"
                params.append(valor)

        for tipo_id in amenidades:
            query += """
                AND EXISTS (
                    SELECT 1
                    FROM intereses_inmueble ii
                    INNER JOIN existencias_interes ei
                        ON ii.id_existencia_interes = ei.id_existencia_interes
                    WHERE ii.id_inmueble = i.id_inmueble
                      AND ii.id_tipo_interes = %s
                      AND ei.estado = 'Sí'
                )"""
            params.append(tipo_id)

        query += f" ORDER BY {ORDENES_CATALOGO[orden][1]}"

        cursor.execute(query, tuple(params))
        publicaciones = _enrich_publications(cursor, cursor.fetchall())

        if formato == "html":
            favoritos_ids = _favoritos_activos(cursor)

    except mysql.connector.Error:
        app.logger.exception("Error al consultar publicaciones en inicio")
        if formato == "json":
            return jsonify(error="No fue posible cargar las publicaciones."), 503
        flash("No fue posible cargar los departamentos en este momento.", "error")
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    if area_mapa:
        try:
            codigos_visibles = {
                codigo for codigo in {
                    pub["codigo_postal"] for pub in publicaciones if pub["ubicacion_mapa"] and pub["codigo_postal"]
                }
                if (centro := centro_postal(codigo)) is not None and centro_en_area(centro, area_mapa)
            }
            publicaciones = [
                pub for pub in publicaciones if pub["ubicacion_mapa"] and pub["codigo_postal"] in codigos_visibles
            ]
        except CentroPostalNoDisponible:
            mensaje = "No fue posible buscar en esta zona. Vuelve a intentarlo."
            if formato == "json":
                return jsonify(error=mensaje), 503
            flash(mensaje, "error")
            area_mapa = None

    if formato == "json":
        return jsonify(publicaciones=[
            {
                "id_publicacion": pub["id_publicacion"],
                "titulo": f"Departamento en {pub['colonia']}",
                "precio": float(pub["precio"]) if pub["precio"] is not None else None,
                "id_colonia": pub["id_colonia"],
                "colonia": pub["colonia"],
                "codigo_postal": pub["codigo_postal"],
                "imagen_url": pub["imagen_url"],
            }
            for pub in publicaciones
        ])

    detalles_activos = any(valor is not None for valor in detalles.values())
    filtros = {
        "id_colonia": str(id_colonia_filtro) if id_colonia_filtro else "",
        "codigo_postal": codigo_postal,
        "precio_min": precio_min_raw if precio_min is not None else "",
        "precio_max": precio_max_raw if precio_max is not None else "",
        "orden": orden,
        "amenidad": amenidades,
        **{
            f"{campo}_min": detalles_raw[campo] if valor is not None else ""
            for campo, valor in detalles.items()
        },
    }
    parametros_busqueda = {clave: valor for clave, valor in filtros.items() if valor}
    if orden == "recientes":
        parametros_busqueda.pop("orden")

    return render_template(
        "inicio.html",
        publicaciones=publicaciones,
        colonias=colonias,
        favoritos_ids=favoritos_ids,
        geoapify_public_api_key=GEOAPIFY_PUBLIC_API_KEY,
        area_mapa=area_mapa,
        vista_mapa=request.args.get("vista") == "mapa",
        imagen_catalogo_placeholder=url_for("static", filename=DEFAULT_IMAGE_REL),
        filtros=filtros,
        detalles_raw=detalles_raw,
        campos_detalle=DETALLES_INMUEBLE,
        tipos_interes=tipos_interes,
        ordenes=ORDENES_CATALOGO,
        hay_filtros=bool(parametros_busqueda or area_mapa),
        filtros_abiertos=bool(detalles_activos or errores_detalles or amenidades),
        parametros_resultados={**parametros_busqueda, **(area_mapa or {}),
                              **({"vista": "mapa"} if request.args.get("vista") == "mapa" else {})},
    )


# ─────────────────────────────────────────────
#  API DE DETALLE Y CONTACTO
# ─────────────────────────────────────────────
ARRENDADOR_DE_PUBLICACION = """
    LEFT JOIN usuarios arr ON arr.id_usuario = (
        SELECT u.id_usuario
        FROM publicaciones_usuario pu
        INNER JOIN usuarios u ON u.id_usuario = pu.id_usuario
        WHERE pu.id_publicacion = p.id_publicacion AND u.id_tipo_usuario = %s
        ORDER BY pu.id_publicacion_usuario ASC LIMIT 1
    )
"""


def _detalle_publicacion(cursor, id_publicacion: int) -> dict | None:
    cursor.execute(
        f"""SELECT p.id_publicacion, p.titulo, p.descripcion, p.fecha_publicacion,
                   p.fuente, p.url_original,
                   (p.fuente IS NULL OR (i.latitud IS NOT NULL AND i.longitud IS NOT NULL)) AS ubicacion_mapa,
                   i.id_inmueble, i.precio, i.recamaras, i.banos, i.superficie_construida, i.estacionamientos,
                   c.id_colonia, c.nombre AS colonia, cp.numero AS codigo_postal, ti.tipo AS tipo_inmueble,
                   NULLIF(TRIM(CONCAT_WS(' ', arr.nombres, arr.apellidos)), '') AS arrendador
            FROM publicaciones p
            INNER JOIN inmuebles i ON i.id_inmueble = p.id_inmueble
            LEFT JOIN colonias c ON c.id_colonia = i.id_colonia
            LEFT JOIN codigos_postales cp ON cp.id_codigo_postal = c.id_codigo_postal
            LEFT JOIN tipos_inmueble ti ON ti.id_tipo_inmueble = i.id_tipo_inmueble
            {ARRENDADOR_DE_PUBLICACION}
            WHERE p.id_publicacion = %s AND p.activa = 1""",
        (ROL_VENDEDOR, id_publicacion),
    )
    pub = cursor.fetchone()
    if pub is None:
        return None

    cursor.execute(
        """SELECT id_foto_inmueble AS id, url, orden, es_principal
           FROM fotos_inmueble WHERE id_inmueble = %s
             AND url IS NOT NULL AND TRIM(url) <> ''
           ORDER BY es_principal DESC, orden ASC, id_foto_inmueble ASC""",
        (pub["id_inmueble"],),
    )
    imagenes = [
        {**foto, "url": _resolve_foto_url(foto["url"]), "es_principal": indice == 0}
        for indice, foto in enumerate(cursor.fetchall())
    ]
    pub = _enrich_publications(cursor, [pub])[0]
    pub["imagenes"] = imagenes
    if imagenes:
        pub["imagen_url"] = imagenes[0]["url"]
    for campo in ("precio", "banos", "superficie_construida"):
        if pub[campo] is not None:
            pub[campo] = float(pub[campo])
    return pub


@app.get("/departamentos/<int:id_publicacion>")
def detalle_departamento(id_publicacion: int):
    claves = ("id_colonia", "codigo_postal", "precio_min", "precio_max", "orden", "vista", "amenidad",
              *LIMITES_MAPA, *(f"{campo}_min" for campo in DETALLES_INMUEBLE))
    resultados = url_for("inicio", **{clave: request.args.getlist(clave) for clave in claves if clave in request.args})
    publicacion = None
    favoritos_ids = set()
    visitante = {}
    propio = False
    tiene_telefono = False
    aviso = "Este departamento ya no está disponible"
    codigo = 404
    try:
        with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
            publicacion = _detalle_publicacion(cursor, id_publicacion)
            favoritos_ids = _favoritos_activos(cursor)
            if publicacion is not None:
                codigo = 200
                contacto = _contacto_publicacion(cursor, id_publicacion)
                tiene_telefono = bool(contacto and _telefono_whatsapp(contacto["telefono"]))
                if "id_usuario" in session:
                    propio = _es_dueno_publicacion(cursor, id_publicacion)
                    if not propio:
                        cursor.execute(
                            "SELECT TRIM(CONCAT_WS(' ', nombres, apellidos)) AS nombre, correo FROM usuarios WHERE id_usuario = %s",
                            (session["id_usuario"],),
                        )
                        visitante = cursor.fetchone() or {}
                        correo_arrendador = (contacto or {}).get("correo") or ""
                        if correo_arrendador and (visitante.get("correo") or "").casefold() == correo_arrendador.casefold():
                            visitante = {}
    except mysql.connector.Error:
        app.logger.exception("Error al cargar la página de detalle")
        publicacion = None
        aviso = "No se pudo cargar el departamento"
        codigo = 503

    respuesta = app.make_response((render_template(
        "detalle_departamento.html", pub=publicacion, aviso=aviso, resultados=resultados,
        favoritos_ids=favoritos_ids, geoapify_public_api_key=GEOAPIFY_PUBLIC_API_KEY,
        imagen_placeholder=url_for("static", filename=DEFAULT_IMAGE_REL),
        visitante=visitante, propio=propio, tiene_telefono=tiene_telefono,
        mensaje_inicial=_mensaje_contacto(publicacion["colonia"]) if publicacion else "",
    ), codigo))
    respuesta.cache_control.no_store = True
    return respuesta


def _contacto_publicacion(cursor, id_publicacion: int, *, bloquear: bool = False) -> dict | None:
    bloqueo = "FOR SHARE OF p" if bloquear else ""
    cursor.execute(
        f"""SELECT arr.id_usuario, arr.correo, arr.telefono, c.nombre AS colonia
            FROM publicaciones p {ARRENDADOR_DE_PUBLICACION}
            LEFT JOIN inmuebles i ON i.id_inmueble = p.id_inmueble
            LEFT JOIN colonias c ON c.id_colonia = i.id_colonia
            WHERE p.id_publicacion = %s AND p.activa = 1 {bloqueo}""",
        (ROL_VENDEDOR, id_publicacion),
    )
    return cursor.fetchone()


def _es_dueno_publicacion(cursor, id_publicacion: int) -> bool:
    if "id_usuario" not in session:
        return False
    cursor.execute(
        "SELECT 1 FROM publicaciones_usuario WHERE id_publicacion = %s AND id_usuario = %s LIMIT 1",
        (id_publicacion, session["id_usuario"]),
    )
    return cursor.fetchone() is not None


def _mensaje_contacto(colonia: str | None) -> str:
    zona = f" en {colonia}" if colonia else ""
    return f"Hola, me interesa el departamento{zona} que vi en Rentify. ¿Sigue disponible?"


def _telefono_whatsapp(telefono: str | None) -> str | None:
    original = (telefono or "").strip()
    if not re.fullmatch(r"\+?[0-9 ()-]+", original):
        return None
    numero = re.sub(r"[^0-9]", "", original)
    if len(numero) == 10 and not original.startswith("+"):
        numero = "52" + numero
    if len(numero) == 13 and numero.startswith("521"):
        numero = "52" + numero[3:]
    return numero if re.fullmatch(r"[1-9][0-9]{9,14}", numero) else None


@app.get("/api/publicaciones/<int:id_publicacion>")
def detalle_publicacion(id_publicacion: int):
    try:
        with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
            publicacion = _detalle_publicacion(cursor, id_publicacion)
    except mysql.connector.Error:
        app.logger.exception("Error al cargar el detalle de una publicación")
        return jsonify(error="No fue posible consultar la publicación."), 503
    if publicacion is None:
        return jsonify(error="Publicación no disponible."), 404

    respuesta = jsonify(publicacion=publicacion, csrf_token=get_csrf_token())
    respuesta.cache_control.no_store = True
    return respuesta


@app.get("/api/publicaciones/<int:id_publicacion>/telefono")
def telefono_arrendador(id_publicacion: int):
    if "id_usuario" not in session:
        return jsonify(error="Inicia sesión para ver el teléfono."), 401
    try:
        with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
            contacto = _contacto_publicacion(cursor, id_publicacion)
    except mysql.connector.Error:
        app.logger.exception("Error al consultar el teléfono del arrendador")
        return jsonify(error="No fue posible consultar el teléfono."), 503
    if not contacto or not contacto["telefono"]:
        return jsonify(error="Teléfono no disponible."), 404
    if request.args.get("canal") == "whatsapp":
        numero = _telefono_whatsapp(contacto["telefono"])
        if not numero:
            return jsonify(error="WhatsApp no está disponible para esta publicación."), 404
        texto = urlencode({"text": _mensaje_contacto(contacto["colonia"])})
        respuesta = redirect(f"https://wa.me/{numero}?{texto}")
    else:
        respuesta = jsonify(telefono=contacto["telefono"])
    respuesta.cache_control.no_store = True
    return respuesta


def _permitir_consulta(cursor, ventana: int) -> bool:
    actores = {f"ip:{request.remote_addr or 'desconocida'}": 10}
    if "id_usuario" in session:
        actores[f"usuario:{session['id_usuario']}"] = 5
    claves = sorted((hmac.digest(app.secret_key.encode(), actor.encode(), "sha256"), limite)
                    for actor, limite in actores.items())
    for clave, limite in claves:
        cursor.execute(
            """INSERT INTO limites_consultas (clave, ventana, cantidad) VALUES (%s, %s, 1)
               ON DUPLICATE KEY UPDATE cantidad = IF(ventana = %s, LEAST(cantidad + 1, %s), 1),
                                       ventana = %s""",
            (clave, ventana, ventana, limite + 1, ventana),
        )
        cursor.execute("SELECT cantidad FROM limites_consultas WHERE clave = %s", (clave,))
        if cursor.fetchone()["cantidad"] > limite:
            return False
    return True


def _validar_consulta(datos: dict) -> tuple[dict, dict]:
    campos = {}
    for campo in ("nombre", "correo", "telefono", "mensaje"):
        valor = datos.get(campo, "")
        campos[campo] = valor.strip() if isinstance(valor, str) else ""

    nombre, correo, telefono, mensaje = (campos[campo] for campo in ("nombre", "correo", "telefono", "mensaje"))
    errores = {}
    if not nombre or len(nombre) > 100 or re.search(r"[\x00-\x1f\x7f]", nombre):
        errores["nombre"] = "Escribe un nombre de hasta 100 caracteres."
    usuario, _, dominio = correo.rpartition("@")
    atomo = r"[a-zA-Z0-9!#$%&'*+/=?^_`{|}~-]+"
    etiqueta = r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    if (len(correo) > 254 or len(usuario) > 64
            or not re.fullmatch(rf"{atomo}(?:\.{atomo})*", usuario)
            or not re.fullmatch(rf"{etiqueta}(?:\.{etiqueta})+", dominio)):
        errores["correo"] = "Escribe un correo electrónico válido."
    if telefono:
        digitos = re.sub(r"[^0-9]", "", telefono)
        if not re.fullmatch(r"\+?[0-9 ()-]+", telefono) or not 10 <= len(digitos) <= 15:
            errores["telefono"] = "Escribe un teléfono válido con 10 a 15 dígitos."
        campos["telefono"] = ("+" if telefono.startswith("+") else "") + digitos
    elif datos.get("telefono") not in (None, "") and not isinstance(datos["telefono"], str):
        errores["telefono"] = "Escribe el teléfono como texto."
    else:
        campos["telefono"] = None
    if not mensaje or len(mensaje) > 1000:
        errores["mensaje"] = "Escribe un mensaje de hasta 1000 caracteres."
    return campos, errores


@app.post("/api/publicaciones/<int:id_publicacion>/consultas")
def crear_consulta(id_publicacion: int):
    ahora = int(time())
    ventana = ahora // VENTANA_CONSULTAS
    try:
        with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
            if not _permitir_consulta(cursor, ventana):
                conn.rollback()
                espera = (ventana + 1) * VENTANA_CONSULTAS - ahora
                return jsonify(error="Has enviado demasiadas solicitudes. Inténtalo más tarde."), 429, {"Retry-After": str(espera)}
            conn.commit()

            datos = request.get_json(silent=True) if request.is_json else request.form
            if datos is None or (request.is_json and not isinstance(datos, dict)):
                return jsonify(error="El cuerpo de la consulta debe ser un objeto JSON o un formulario."), 400
            consulta, errores = _validar_consulta(datos)
            if errores:
                return jsonify(errores=errores), 422

            contacto = _contacto_publicacion(cursor, id_publicacion, bloquear=True)
            if contacto is None:
                return jsonify(error="Publicación no disponible."), 404
            destinatario = (contacto["correo"] or "").strip()
            if destinatario and destinatario.casefold() == consulta["correo"].casefold():
                return jsonify(error="No puedes contactarte desde tu propia publicación."), 403
            if _es_dueno_publicacion(cursor, id_publicacion):
                return jsonify(error="No puedes contactarte desde tu propia publicación."), 403

            cursor.execute(
                """INSERT INTO consultas (id_publicacion, nombre, correo, telefono, mensaje)
                   VALUES (%s, %s, %s, %s, %s)""",
                (id_publicacion, consulta["nombre"], consulta["correo"], consulta["telefono"], consulta["mensaje"]),
            )
            id_consulta = cursor.lastrowid
            conn.commit()
    except mysql.connector.Error:
        app.logger.exception("Error al guardar una consulta")
        return jsonify(error="No fue posible guardar la consulta."), 503

    try:
        enviado = enviar_correo_consulta({**consulta, "id": id_consulta, "id_publicacion": id_publicacion}, contacto)
    except Exception as error:
        app.logger.warning("Falló el correo de la consulta %s (%s)", id_consulta, type(error).__name__)
        enviado = False
    return jsonify(id=id_consulta, estatus="nuevo", correo_enviado=enviado), 201


@app.get("/terminos-de-uso", defaults={"documento": "terminos_de_uso"}, endpoint="terminos_de_uso")
@app.get("/politica-de-privacidad", defaults={"documento": "politica_de_privacidad"}, endpoint="politica_de_privacidad")
def documento_legal(documento: str):
    favoritos_ids = set()
    if session.get("id_tipo_usuario") == ROL_CLIENTE and "id_usuario" in session:
        try:
            with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
                favoritos_ids = _favoritos_activos(cursor)
        except mysql.connector.Error:
            app.logger.exception("Error al cargar el contador de favoritos")
    return render_template(f"{documento}.html", favoritos_ids=favoritos_ids)


# ─────────────────────────────────────────────
#  LOGIN
# ─────────────────────────────────────────────
@app.route("/login")
def login():
    return render_template("login.html")


@app.route("/login", methods=["POST"])
def login_post():
    correo = request.form.get("correo", "").strip()
    password = request.form.get("password", "")

    if not correo or not password:
        flash("Por favor completa todos los campos.", "error")
        return render_template("login.html")

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """SELECT id_usuario, nombres, apellidos, correo, contraseña, id_tipo_usuario
               FROM usuarios
               WHERE correo = %s
               LIMIT 1""",
            (correo,),
        )
        usuario = cursor.fetchone()

        if usuario is None or not _verify_password(usuario["contraseña"], password):
            flash("Correo o contraseña incorrectos.", "error")
            return render_template("login.html")

        if usuario["contraseña"] and not _is_password_hashed(usuario["contraseña"]):
            try:
                cursor.execute(
                    "UPDATE usuarios SET contraseña = %s WHERE id_usuario = %s",
                    (generate_password_hash(password), usuario["id_usuario"]),
                )
                conn.commit()
            except mysql.connector.Error:
                conn.rollback()

        session.clear()
        session["id_usuario"] = usuario["id_usuario"]
        session["nombres"] = usuario["nombres"]
        session["correo"] = usuario["correo"]
        session["id_tipo_usuario"] = usuario["id_tipo_usuario"]

        flash(f"¡Bienvenido/a de vuelta, {usuario['nombres']}!", "success")
        return redirect(_get_safe_redirect_url("inicio"))

    except mysql.connector.Error:
        app.logger.exception("Error al iniciar sesión")
        flash("No fue posible iniciar sesión. Inténtalo de nuevo.", "error")
        return render_template("login.html")
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


# ─────────────────────────────────────────────
#  LOGOUT
# ─────────────────────────────────────────────
@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Sesión cerrada correctamente.", "success")
    return redirect(url_for("inicio"))


# ─────────────────────────────────────────────
#  REGISTRO
# ─────────────────────────────────────────────
@app.route("/registro")
def registro():
    hoy = date.today().isoformat()
    return render_template("registro.html", hoy=hoy)


@app.route("/registro", methods=["POST"])
def registro_post():
    hoy = date.today().isoformat()

    nombres = request.form.get("nombres", "").strip()
    apellidos = request.form.get("apellidos", "").strip()
    fecha_nacimiento = request.form.get("fecha_nacimiento", "").strip()
    correo = request.form.get("correo", "").strip()
    telefono = request.form.get("telefono", "").strip() or None
    tipo_usuario = request.form.get("tipo_usuario", "").strip()
    password = request.form.get("password", "")
    confirmar = request.form.get("confirmar_password", "")

    errores = []
    edad_calculada = None

    if not nombres or len(nombres) > 45:
        errores.append("El nombre es obligatorio y debe tener máximo 45 caracteres.")
    if not apellidos or len(apellidos) > 45:
        errores.append("Los apellidos son obligatorios y deben tener máximo 45 caracteres.")
    if not fecha_nacimiento:
        errores.append("La fecha de nacimiento es obligatoria.")
    else:
        try:
            nacimiento = datetime.strptime(fecha_nacimiento, "%Y-%m-%d").date()
            if nacimiento > date.today():
                errores.append("La fecha de nacimiento no puede ser futura.")
            else:
                edad_calculada = _calculate_age(nacimiento)
                if edad_calculada < 18:
                    errores.append("Debes tener al menos 18 años para registrarte.")
        except ValueError:
            errores.append("La fecha de nacimiento no tiene un formato válido.")

    if not correo or len(correo) > 60 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", correo):
        errores.append("Ingresa un correo electrónico válido (máximo 60 caracteres).")
    if telefono is not None and (len(telefono) > 15 or not re.fullmatch(r"[0-9]{10,15}", telefono)):
        errores.append("Ingresa un teléfono válido de 10 a 15 dígitos.")
    if tipo_usuario not in ("1", "2"):
        errores.append("Selecciona un tipo de cuenta válido.")
    if len(password) < 6 or len(password) > 30:
        errores.append("La contraseña debe tener entre 6 y 30 caracteres.")
    if password != confirmar:
        errores.append("Las contraseñas no coinciden.")

    if errores:
        for err in errores:
            flash(err, "error")
        return render_template("registro.html", hoy=hoy)

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        _lock_user_email_changes(cursor)
        cursor.execute("SELECT id_usuario FROM usuarios WHERE correo = %s LIMIT 1", (correo,))
        if cursor.fetchone():
            flash("Ya existe una cuenta con ese correo electrónico.", "error")
            return render_template("registro.html", hoy=hoy)

        sql = """
            INSERT INTO usuarios
                (nombres, apellidos, edad, fecha_nacimiento, contraseña, correo, telefono, id_tipo_usuario)
            VALUES
                (%s, %s, %s, %s, %s, %s, %s, %s)
        """
        cursor.execute(
            sql,
            (
                nombres,
                apellidos,
                edad_calculada,
                fecha_nacimiento,
                generate_password_hash(password),
                correo,
                telefono,
                int(tipo_usuario),
            ),
        )
        conn.commit()

        flash("¡Cuenta creada con éxito! Ya puedes iniciar sesión.", "success")
        return redirect(url_for("login"))

    except mysql.connector.Error:
        if conn is not None:
            conn.rollback()
        app.logger.exception("Error al registrar usuario")
        flash("No fue posible crear la cuenta. Verifica tus datos e inténtalo de nuevo.", "error")
        return render_template("registro.html", hoy=hoy)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


# ─────────────────────────────────────────────
#  PUBLICAR DEPARTAMENTO (SOLO VENDEDOR)
# ─────────────────────────────────────────────
@app.route("/publicar", methods=["GET", "POST"])
@role_required(ROL_VENDEDOR)
def publicar():
    conn = None
    cursor = None
    catalogs = {
        "colonias": [],
        "tipos_inmueble": [],
        "tipos_interes": [],
        "existencias_interes": [],
        "detalles_inmueble": DETALLES_INMUEBLE,
    }
    form_data = {
        "titulo": "",
        "id_tipo_inmueble": "",
        "id_colonia": "",
        "precio": "",
        "descripcion": "",
        "intereses": {},
    }

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        catalogs = _load_publish_catalogs(cursor)

        if request.method == "GET":
            if len(catalogs["tipos_inmueble"]) == 1:
                form_data["id_tipo_inmueble"] = str(catalogs["tipos_inmueble"][0]["id_tipo_inmueble"])
            return render_template("publicar.html", catalogs=catalogs, form_data=form_data)

        form_data, payload, errores = _validate_listing_form(catalogs, require_photo=True)
        if errores:
            for err in errores:
                flash(err, "error")
            return render_template("publicar.html", catalogs=catalogs, form_data=form_data), 400

        saved_path, foto_db_url = _save_uploaded_image(payload["image_bytes"], payload["detected_ext"])

        try:
            if conn.in_transaction:
                conn.commit()
            conn.start_transaction()

            cursor.execute(
                """INSERT INTO inmuebles (
                       precio, id_colonia, id_tipo_inmueble, recamaras,
                       banos, estacionamientos, superficie_construida
                   ) VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (
                    payload["precio"], payload["id_colonia"], payload["id_tipo_inmueble"],
                    payload["detalles"]["recamaras"], payload["detalles"]["banos"],
                    payload["detalles"]["estacionamientos"], payload["detalles"]["superficie_construida"],
                ),
            )
            id_inmueble = cursor.lastrowid

            cursor.execute(
                """INSERT INTO publicaciones (id_inmueble, titulo, descripcion, activa)
                   VALUES (%s, %s, %s, 1)""",
                (id_inmueble, payload["titulo"], payload["descripcion"]),
            )
            id_publicacion = cursor.lastrowid

            cursor.execute(
                """INSERT INTO publicaciones_usuario (id_usuario, id_publicacion)
                   VALUES (%s, %s)""",
                (session["id_usuario"], id_publicacion),
            )

            cursor.execute(
                """INSERT INTO fotos_inmueble (url, id_inmueble, orden, es_principal)
                   VALUES (%s, %s, 1, 1)""",
                (foto_db_url, id_inmueble),
            )

            for id_tipo_interes, id_existencia_interes in payload["selected_intereses"].items():
                cursor.execute(
                    """INSERT INTO intereses_inmueble (id_inmueble, id_tipo_interes, id_existencia_interes)
                       VALUES (%s, %s, %s)""",
                    (id_inmueble, id_tipo_interes, id_existencia_interes),
                )

            conn.commit()
        except Exception:
            conn.rollback()
            if os.path.isfile(saved_path):
                try:
                    os.remove(saved_path)
                except OSError:
                    pass
            raise

        flash("¡Departamento publicado con éxito! Ya aparece en el inicio.", "success")
        return redirect(url_for("inicio"))

    except mysql.connector.Error:
        app.logger.exception("Error de base de datos al publicar departamento")
        flash("No fue posible guardar la publicación. Inténtalo nuevamente.", "error")
        return render_template("publicar.html", catalogs=catalogs, form_data=form_data), 500
    except OSError:
        app.logger.exception("Error al guardar fotografía en disco")
        flash("No fue posible almacenar la fotografía. Inténtalo nuevamente.", "error")
        return render_template("publicar.html", catalogs=catalogs, form_data=form_data), 500
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


# ─────────────────────────────────────────────
#  MIS PUBLICACIONES: LISTAR, EDITAR Y BAJA LÓGICA
# ─────────────────────────────────────────────
@app.route("/mis-publicaciones")
@role_required(ROL_VENDEDOR)
def mis_publicaciones():
    publicaciones = []
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """SELECT
                   p.id_publicacion,
                   p.titulo,
                   p.descripcion,
                   p.activa,
                   p.fecha_publicacion,
                   (
                       SELECT h.motivo
                       FROM historial_estatus_publicaciones h
                       WHERE p.activa = 0 AND h.publicacion_id = p.id_publicacion AND h.estatus_nuevo = 0
                       ORDER BY h.id_historial DESC
                       LIMIT 1
                   ) AS motivo_baja,
                   i.id_inmueble,
                   i.precio,
                   ti.tipo AS tipo_inmueble,
                   col.id_colonia,
                   col.nombre AS colonia,
                   cp.numero AS codigo_postal,
                   (
                       SELECT f.url
                       FROM fotos_inmueble f
                       WHERE f.id_inmueble = i.id_inmueble
                       ORDER BY f.es_principal DESC, f.orden ASC, f.id_foto_inmueble ASC
                       LIMIT 1
                   ) AS foto_url
               FROM publicaciones p
               INNER JOIN publicaciones_usuario pu ON pu.id_publicacion = p.id_publicacion
               LEFT JOIN inmuebles i ON p.id_inmueble = i.id_inmueble
               LEFT JOIN colonias col ON i.id_colonia = col.id_colonia
               LEFT JOIN codigos_postales cp ON col.id_codigo_postal = cp.id_codigo_postal
               LEFT JOIN tipos_inmueble ti ON i.id_tipo_inmueble = ti.id_tipo_inmueble
               WHERE pu.id_usuario = %s
               ORDER BY p.activa DESC, p.id_publicacion DESC""",
            (session["id_usuario"],),
        )
        publicaciones = _enrich_publications(cursor, cursor.fetchall())

    except mysql.connector.Error:
        app.logger.exception("Error al cargar Mis publicaciones")
        flash("No fue posible cargar tus publicaciones.", "error")
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    return render_template(
        "mis_publicaciones.html", publicaciones=publicaciones, motivos_baja=MOTIVOS_BAJA
    )


@app.route("/mis-publicaciones/<int:id_publicacion>/editar", methods=["GET", "POST"])
@role_required(ROL_VENDEDOR)
def editar_publicacion(id_publicacion: int):
    conn = None
    cursor = None
    catalogs = {
        "colonias": [],
        "tipos_inmueble": [],
        "tipos_interes": [],
        "existencias_interes": [],
        "detalles_inmueble": DETALLES_INMUEBLE,
    }
    form_data = {}
    foto_actual_url = url_for("static", filename=DEFAULT_IMAGE_REL)

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        status, pub = _fetch_owned_publication(cursor, id_publicacion, session["id_usuario"])
        if status == "not_found":
            return (
                render_template(
                    "error_estado.html",
                    titulo="Publicación no encontrada",
                    mensaje="La publicación que intentas editar no existe.",
                    destino_url=url_for("mis_publicaciones"),
                    destino_texto="Volver a Mis publicaciones",
                ),
                404,
            )
        if status == "forbidden":
            return (
                render_template(
                    "error_estado.html",
                    titulo="Acceso denegado",
                    mensaje="No tienes permiso para editar una publicación que pertenece a otro vendedor.",
                    destino_url=url_for("mis_publicaciones"),
                    destino_texto="Volver a Mis publicaciones",
                ),
                403,
            )

        if pub["activa"] != 1:
            flash("Esta publicación fue dada de baja y ya no puede editarse.", "error")
            return redirect(url_for("mis_publicaciones"))

        catalogs = _load_publish_catalogs(cursor)
        foto_actual_url = _resolve_foto_url(pub.get("foto_url"))

        if request.method == "GET":
            cursor.execute(
                """SELECT id_tipo_interes, id_existencia_interes
                   FROM intereses_inmueble
                   WHERE id_inmueble = %s""",
                (pub["id_inmueble"],),
            )
            intereses_actuales = {
                row["id_tipo_interes"]: str(row["id_existencia_interes"])
                for row in cursor.fetchall()
            }
            form_data = {
                "titulo": _texto_sin_ubicacion_exacta(pub["titulo"]),
                "id_tipo_inmueble": str(pub["id_tipo_inmueble"] or ""),
                "id_colonia": str(pub["id_colonia"] or ""),
                "precio": f"{pub['precio']:.2f}" if pub["precio"] is not None else "",
                "descripcion": _texto_sin_ubicacion_exacta(pub["descripcion"]),
                "intereses": intereses_actuales,
                "detalles": {
                    campo: pub[campo] if pub[campo] is not None else ""
                    for campo in DETALLES_INMUEBLE
                },
            }
            return render_template(
                "editar_publicacion.html",
                id_publicacion=id_publicacion,
                catalogs=catalogs,
                form_data=form_data,
                foto_actual_url=foto_actual_url,
            )

        # ── POST: validar cambios y actualizar en transacción ──────────────
        form_data, payload, errores = _validate_listing_form(catalogs, require_photo=False)
        if errores:
            for err in errores:
                flash(err, "error")
            return (
                render_template(
                    "editar_publicacion.html",
                    id_publicacion=id_publicacion,
                    catalogs=catalogs,
                    form_data=form_data,
                    foto_actual_url=foto_actual_url,
                ),
                400,
            )

        new_saved_path = None
        new_foto_db_url = None
        foto_a_eliminar = None

        if payload["has_new_photo"]:
            new_saved_path, new_foto_db_url = _save_uploaded_image(
                payload["image_bytes"], payload["detected_ext"]
            )

        try:
            if conn.in_transaction:
                conn.commit()
            conn.start_transaction()

            detalles = {
                campo: payload["detalles"][campo] if campo in request.form else pub[campo]
                for campo in DETALLES_INMUEBLE
            }
            cursor.execute(
                """UPDATE inmuebles
                   SET precio = %s, id_colonia = %s, id_tipo_inmueble = %s,
                       recamaras = %s, banos = %s, estacionamientos = %s, superficie_construida = %s
                   WHERE id_inmueble = %s""",
                (
                    payload["precio"],
                    payload["id_colonia"],
                    payload["id_tipo_inmueble"],
                    detalles["recamaras"],
                    detalles["banos"],
                    detalles["estacionamientos"],
                    detalles["superficie_construida"],
                    pub["id_inmueble"],
                ),
            )

            cursor.execute(
                """UPDATE publicaciones
                   SET titulo = %s, descripcion = %s
                   WHERE id_publicacion = %s""",
                (payload["titulo"], payload["descripcion"], id_publicacion),
            )

            if new_foto_db_url:
                cursor.execute(
                    """SELECT id_foto_inmueble, url FROM fotos_inmueble WHERE id_inmueble = %s
                       ORDER BY es_principal DESC, orden ASC, id_foto_inmueble ASC LIMIT 1 FOR UPDATE""",
                    (pub["id_inmueble"],),
                )
                foto_row = cursor.fetchone()
                if foto_row:
                    cursor.execute(
                        "UPDATE fotos_inmueble SET url = %s, es_principal = 1 WHERE id_foto_inmueble = %s",
                        (new_foto_db_url, foto_row["id_foto_inmueble"]),
                    )
                    if foto_row["url"]:
                        cursor.execute("SELECT 1 FROM fotos_inmueble WHERE url = %s LIMIT 1", (foto_row["url"],))
                        if not cursor.fetchone():
                            foto_a_eliminar = foto_row["url"]
                else:
                    cursor.execute(
                        "INSERT INTO fotos_inmueble (url, id_inmueble, orden, es_principal) VALUES (%s, %s, 1, 1)",
                        (new_foto_db_url, pub["id_inmueble"]),
                    )

            for tipo_row in catalogs["tipos_interes"]:
                tipo_id = tipo_row["id_tipo_interes"]
                if tipo_id in payload["selected_intereses"]:
                    exist_id = payload["selected_intereses"][tipo_id]
                    cursor.execute(
                        """SELECT id_interes_inmueble
                           FROM intereses_inmueble
                           WHERE id_inmueble = %s AND id_tipo_interes = %s
                           LIMIT 1""",
                        (pub["id_inmueble"], tipo_id),
                    )
                    existing_int = cursor.fetchone()
                    if existing_int:
                        cursor.execute(
                            """UPDATE intereses_inmueble
                               SET id_existencia_interes = %s
                               WHERE id_interes_inmueble = %s""",
                            (exist_id, existing_int["id_interes_inmueble"]),
                        )
                    else:
                        cursor.execute(
                            """INSERT INTO intereses_inmueble (id_inmueble, id_tipo_interes, id_existencia_interes)
                               VALUES (%s, %s, %s)""",
                            (pub["id_inmueble"], tipo_id, exist_id),
                        )
                else:
                    cursor.execute(
                        """DELETE FROM intereses_inmueble
                           WHERE id_inmueble = %s AND id_tipo_interes = %s""",
                        (pub["id_inmueble"], tipo_id),
                    )

            conn.commit()
        except Exception:
            conn.rollback()
            if new_saved_path and os.path.isfile(new_saved_path):
                try:
                    os.remove(new_saved_path)
                except OSError:
                    pass
            raise

        if foto_a_eliminar:
            _remove_uploaded_file_if_local(foto_a_eliminar)

        flash("Cambios guardados correctamente en tu publicación.", "success")
        return redirect(url_for("mis_publicaciones"))

    except mysql.connector.Error:
        app.logger.exception("Error de base de datos al editar publicación")
        flash("No fue posible guardar los cambios. Inténtalo de nuevo.", "error")
        return (
            render_template(
                "editar_publicacion.html",
                id_publicacion=id_publicacion,
                catalogs=catalogs,
                form_data=form_data,
                foto_actual_url=foto_actual_url,
            ),
            500,
        )
    except OSError:
        app.logger.exception("Error al guardar nueva fotografía en edición")
        flash("No fue posible guardar la nueva fotografía.", "error")
        return (
            render_template(
                "editar_publicacion.html",
                id_publicacion=id_publicacion,
                catalogs=catalogs,
                form_data=form_data,
                foto_actual_url=foto_actual_url,
            ),
            500,
        )
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


def _faltantes_para_reactivar(pub: dict) -> list[str]:
    faltantes = []
    if not _texto_sin_ubicacion_exacta(pub["titulo"]):
        faltantes.append("título")
    if not _texto_sin_ubicacion_exacta(pub["descripcion"]):
        faltantes.append("descripción")
    if not pub["id_colonia"] or not pub["id_codigo_postal"]:
        faltantes.append("colonia con código postal")
    if not pub["id_tipo_inmueble"]:
        faltantes.append("tipo de inmueble")
    if _parse_positive_decimal(str(pub["precio"])) is None:
        faltantes.append("precio mensual válido")
    return faltantes


@app.route("/mis-publicaciones/<int:id_publicacion>/estatus", methods=["POST"])
def cambiar_estatus_publicacion(id_publicacion: int):
    id_usuario = session.get("id_usuario")
    if id_usuario is None:
        return jsonify(error="Inicia sesión de nuevo para cambiar el estatus."), 401
    if session.get("id_tipo_usuario") != ROL_VENDEDOR:
        return jsonify(error="Solo un vendedor puede cambiar el estatus de sus publicaciones."), 403

    accion = request.form.get("accion")
    if accion not in ("baja", "reactivar"):
        return jsonify(error="El cambio de estatus solicitado no es válido."), 400

    nuevo_estatus = 0 if accion == "baja" else 1
    motivo = None
    comentario = None
    if nuevo_estatus == 0:
        motivo = request.form.get("motivo", "").strip()
        texto = request.form.get("comentario", "").replace("\r\n", "\n").replace("\r", "\n")
        comentario = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", texto).strip() or None
        errores = {}
        if motivo not in MOTIVOS_BAJA:
            errores["motivo"] = "Selecciona un motivo de baja válido."
        if len(texto) > 300:
            errores["comentario"] = "Escribe como máximo 300 caracteres."
        elif motivo == "otro" and not comentario:
            errores["comentario"] = "Escribe un comentario cuando el motivo sea «Otro»."
        if errores:
            return jsonify(errores=errores), 422

    conn = None
    cursor = None
    try:
        conn = get_connection()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """SELECT p.activa, p.titulo, p.descripcion, i.precio,
                      col.id_colonia, cp.id_codigo_postal, ti.id_tipo_inmueble
               FROM publicaciones p
               INNER JOIN publicaciones_usuario pu ON pu.id_publicacion = p.id_publicacion
               LEFT JOIN inmuebles i ON p.id_inmueble = i.id_inmueble
               LEFT JOIN colonias col ON i.id_colonia = col.id_colonia
               LEFT JOIN codigos_postales cp ON col.id_codigo_postal = cp.id_codigo_postal
               LEFT JOIN tipos_inmueble ti ON i.id_tipo_inmueble = ti.id_tipo_inmueble
               WHERE p.id_publicacion = %s AND pu.id_usuario = %s
               LIMIT 1 FOR UPDATE OF p, pu, i""",
            (id_publicacion, id_usuario),
        )
        pub = cursor.fetchone()
        if pub is None:
            return jsonify(error="No se encontró una publicación tuya con ese identificador."), 404

        estatus_anterior = pub["activa"]
        if estatus_anterior == nuevo_estatus:
            # A retry after a successful commit should show the saved reason without adding an event.
            if nuevo_estatus == 0:
                cursor.execute(
                    """SELECT motivo FROM historial_estatus_publicaciones
                       WHERE publicacion_id = %s AND estatus_nuevo = 0
                       ORDER BY id_historial DESC LIMIT 1""",
                    (id_publicacion,),
                )
                ultima_baja = cursor.fetchone()
                motivo = ultima_baja["motivo"] if ultima_baja else None
            return jsonify(activa=bool(nuevo_estatus), motivo=MOTIVOS_BAJA.get(motivo))

        if nuevo_estatus == 1:
            faltantes = _faltantes_para_reactivar(pub)
            if faltantes:
                return jsonify(error=f"No se puede reactivar. Revisa estos datos: {', '.join(faltantes)}."), 422

        cursor.execute(
            "UPDATE publicaciones SET activa = %s WHERE id_publicacion = %s",
            (nuevo_estatus, id_publicacion),
        )
        cursor.execute(
            """INSERT INTO historial_estatus_publicaciones
                   (publicacion_id, estatus_anterior, estatus_nuevo, motivo, comentario, usuario)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (id_publicacion, estatus_anterior, nuevo_estatus, motivo, comentario, id_usuario),
        )
        conn.commit()
        return jsonify(activa=bool(nuevo_estatus), motivo=MOTIVOS_BAJA.get(motivo))

    except mysql.connector.Error:
        app.logger.exception("Error al cambiar el estatus de una publicación")
        return jsonify(error="No fue posible guardar el cambio de estatus. Inténtalo de nuevo."), 500
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            if conn.in_transaction:
                conn.rollback()
            conn.close()


# ─────────────────────────────────────────────
#  CLIENTE: FAVORITOS
# ─────────────────────────────────────────────
@app.route("/mis-favoritos")
@role_required(ROL_CLIENTE)
def mis_favoritos():
    publicaciones = []
    favoritos_ids = set()
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """SELECT
                   p.id_publicacion,
                   p.titulo,
                   p.descripcion,
                   p.fecha_publicacion,
                   i.id_inmueble,
                   i.precio,
                   ti.tipo AS tipo_inmueble,
                   col.id_colonia,
                   col.nombre AS colonia,
                   cp.numero AS codigo_postal,
                   (
                       SELECT f.url
                       FROM fotos_inmueble f
                       WHERE f.id_inmueble = i.id_inmueble
                       ORDER BY f.es_principal DESC, f.orden ASC, f.id_foto_inmueble ASC
                       LIMIT 1
                   ) AS foto_url
               FROM favoritos fav
               INNER JOIN publicaciones p ON fav.id_publicacion = p.id_publicacion
               INNER JOIN inmuebles i ON p.id_inmueble = i.id_inmueble
               INNER JOIN colonias col ON i.id_colonia = col.id_colonia
               INNER JOIN codigos_postales cp ON col.id_codigo_postal = cp.id_codigo_postal
               INNER JOIN tipos_inmueble ti ON i.id_tipo_inmueble = ti.id_tipo_inmueble
               WHERE fav.id_usuario = %s AND p.activa = 1
               ORDER BY fav.id_favorito DESC""",
            (session["id_usuario"],),
        )
        publicaciones = _enrich_publications(cursor, cursor.fetchall())
        favoritos_ids = _favoritos_activos(cursor)

    except mysql.connector.Error:
        app.logger.exception("Error al consultar Mis favoritos")
        flash("No fue posible cargar tus favoritos en este momento.", "error")
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    return render_template("mis_favoritos.html", publicaciones=publicaciones, favoritos_ids=favoritos_ids)


@app.route("/favoritos/agregar/<int:id_publicacion>", methods=["POST"])
@role_required(ROL_CLIENTE)
def agregar_favorito(id_publicacion: int):
    destino = _get_safe_redirect_url("inicio")
    ajax = request.accept_mimetypes.best == "application/json"
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """SELECT id_publicacion
               FROM publicaciones
               WHERE id_publicacion = %s AND activa = 1
               LIMIT 1""",
            (id_publicacion,),
        )
        if cursor.fetchone() is None:
            if ajax:
                return jsonify(error="Este departamento no existe o ya no está disponible."), 404
            flash("Este departamento no existe o ya no está disponible.", "error")
            return redirect(destino)

        cursor.execute(
            """INSERT IGNORE INTO favoritos (id_usuario, id_publicacion)
               VALUES (%s, %s)""",
            (session["id_usuario"], id_publicacion),
        )
        if ajax:
            total = len(_favoritos_activos(cursor))
            conn.commit()
            return jsonify(total=total, guardado=True)
        conn.commit()

        if cursor.rowcount == 1:
            flash("Departamento guardado en tus favoritos.", "success")
        else:
            flash("Este departamento ya estaba guardado en tus favoritos.", "success")
        return redirect(destino)

    except mysql.connector.Error:
        if conn is not None:
            conn.rollback()
        app.logger.exception("Error al guardar favorito")
        if ajax:
            return jsonify(error="No fue posible guardar este departamento en favoritos."), 503
        flash("No fue posible guardar este departamento en favoritos.", "error")
        return redirect(destino)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


@app.route("/favoritos/quitar/<int:id_publicacion>", methods=["POST"])
@role_required(ROL_CLIENTE)
def quitar_favorito(id_publicacion: int):
    destino = _get_safe_redirect_url("mis_favoritos")
    ajax = request.accept_mimetypes.best == "application/json"
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """DELETE FROM favoritos
               WHERE id_usuario = %s AND id_publicacion = %s""",
            (session["id_usuario"], id_publicacion),
        )
        if ajax:
            total = len(_favoritos_activos(cursor))
            conn.commit()
            return jsonify(total=total, guardado=False)
        conn.commit()

        if cursor.rowcount > 0:
            flash("Departamento eliminado de tus favoritos.", "success")
        else:
            flash("Ese departamento no estaba en tus favoritos.", "error")
        return redirect(destino)

    except mysql.connector.Error:
        if conn is not None:
            conn.rollback()
        app.logger.exception("Error al quitar favorito")
        if ajax:
            return jsonify(error="No fue posible quitar este departamento de favoritos."), 503
        flash("No fue posible quitar este departamento de favoritos.", "error")
        return redirect(destino)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


# ─────────────────────────────────────────────
#  CUENTA
# ─────────────────────────────────────────────
@app.route("/cuenta")
@login_required
def cuenta():
    return _render_cuenta(editar=request.args.get("editar") == "1")


def _render_cuenta(*, editar=False, datos_perfil=None, errores_perfil=None, estado=200):
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """SELECT u.id_usuario, u.nombres, u.apellidos,
                      u.fecha_nacimiento, u.correo, u.telefono, t.tipo
               FROM usuarios u
               LEFT JOIN tipos_usuario t ON u.id_tipo_usuario = t.id_tipo_usuario
               WHERE u.id_usuario = %s
               LIMIT 1""",
            (session["id_usuario"],),
        )
        usuario = cursor.fetchone()

        if usuario is None:
            session.clear()
            flash("No se encontró tu usuario. Inicia sesión nuevamente.", "error")
            return redirect(url_for("login"))

        tipos_interes = []
        preferencias_ids: set[int] = set()
        if session.get("id_tipo_usuario") == ROL_CLIENTE:
            tipos_interes = _load_interest_catalog(cursor)
            preferencias_ids = {
                row["id_tipo_interes"]
                for row in _load_user_preferences(cursor, session["id_usuario"])
            }

        hoy = date.today()
        nacimiento = usuario["fecha_nacimiento"]
        usuario["edad"] = _calculate_age(nacimiento, hoy) if nacimiento else None

        return render_template(
            "cuenta.html",
            usuario=usuario,
            hoy=hoy.isoformat(),
            editar=editar,
            datos_perfil=datos_perfil or {},
            errores_perfil=errores_perfil or {},
            tipos_interes=tipos_interes,
            preferencias_ids=preferencias_ids,
        ), estado

    except mysql.connector.Error:
        app.logger.exception("Error al cargar cuenta")
        flash("No fue posible cargar la información de tu cuenta.", "error")
        return render_template("cuenta.html", usuario=None, tipos_interes=[], preferencias_ids=set())
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


@app.route("/cuenta/perfil", methods=["POST"])
@login_required
def cuenta_perfil():
    datos = {
        campo: request.form.get(campo, "")
        for campo in ("nombres", "apellidos", "correo", "telefono", "fecha_nacimiento")
    }
    nombres = datos["nombres"].strip()
    apellidos = datos["apellidos"].strip()
    correo = datos["correo"].strip()
    telefono = datos["telefono"].strip() or None

    errores = {}
    if not nombres or len(nombres) > 45:
        errores["nombres"] = "El nombre es obligatorio y debe tener máximo 45 caracteres."
    if not apellidos or len(apellidos) > 45:
        errores["apellidos"] = "Los apellidos son obligatorios y deben tener máximo 45 caracteres."
    if len(correo) > 60 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", correo):
        errores["correo"] = "Ingresa un correo electrónico válido (máximo 60 caracteres)."
    if telefono and not re.fullmatch(r"[0-9]{10,15}", telefono):
        errores["telefono"] = "Ingresa un número de teléfono válido (10 a 15 dígitos)."
    try:
        nacimiento = datetime.strptime(datos["fecha_nacimiento"].strip(), "%Y-%m-%d").date()
        hoy = date.today()
        edad = _calculate_age(nacimiento, hoy)
        if nacimiento > hoy:
            errores["fecha_nacimiento"] = "La fecha de nacimiento no puede ser futura."
        elif edad < 18:
            errores["fecha_nacimiento"] = "Debes tener al menos 18 años."
    except ValueError:
        errores["fecha_nacimiento"] = "Ingresa una fecha de nacimiento válida."

    if errores:
        return _render_cuenta(editar=True, datos_perfil=datos, errores_perfil=errores, estado=422)

    id_usuario = session["id_usuario"]
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        _lock_user_email_changes(cursor)
        cursor.execute("SELECT correo FROM usuarios WHERE id_usuario = %s", (id_usuario,))
        usuario = cursor.fetchone()
        if usuario is None:
            session.clear()
            flash("No se encontró tu usuario. Inicia sesión nuevamente.", "error")
            return redirect(url_for("login"))

        if correo != usuario["correo"]:
            cursor.execute(
                "SELECT id_usuario FROM usuarios WHERE correo = %s AND id_usuario <> %s LIMIT 1",
                (correo, id_usuario),
            )
            if cursor.fetchone() is not None:
                errores["correo"] = "Ya existe una cuenta con ese correo electrónico."

        if not errores:
            cursor.execute(
                """UPDATE usuarios
                   SET nombres = %s, apellidos = %s, fecha_nacimiento = %s,
                       edad = %s, correo = %s, telefono = %s
                   WHERE id_usuario = %s""",
                (nombres, apellidos, nacimiento, edad, correo, telefono, id_usuario),
            )
            conn.commit()
    except mysql.connector.Error:
        if conn is not None:
            conn.rollback()
        app.logger.exception("Error al actualizar el perfil")
        errores["general"] = "No fue posible actualizar tu cuenta. Inténtalo de nuevo."
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    if errores:
        estado = 503 if "general" in errores else 422
        return _render_cuenta(editar=True, datos_perfil=datos, errores_perfil=errores, estado=estado)

    session["nombres"] = nombres
    session["correo"] = correo
    flash("Cambios guardados", "perfil_guardado")
    return redirect(url_for("cuenta"), code=303)


@app.route("/cuenta/actualizar", methods=["POST"])
@login_required
def cuenta_actualizar():
    accion = request.form.get("accion", "").strip()
    actualizar_tel = "telefono" in request.form
    telefono = request.form.get("telefono", "").strip() or None
    password_actual = request.form.get("password_actual", "")
    nueva_password = request.form.get("nueva_password", "")
    confirmar_password = request.form.get("confirmar_password", "")
    actualizar_pwd = (
        accion == "password"
        or bool(password_actual or nueva_password or confirmar_password)
    )

    if not actualizar_tel and not actualizar_pwd:
        flash("No se recibió información para actualizar.", "error")
        return redirect(url_for("cuenta"))

    if actualizar_tel and telefono is not None:
        if len(telefono) > 15 or not re.fullmatch(r"[0-9]{10,15}", telefono):
            flash("Ingresa un número de teléfono válido (10 a 15 dígitos).", "error")
            return redirect(url_for("cuenta"))

    if actualizar_pwd:
        if not password_actual:
            flash("Debes ingresar tu contraseña actual para cambiarla.", "error")
            return redirect(url_for("cuenta"))
        if len(nueva_password) < 6 or len(nueva_password) > 30:
            flash("La nueva contraseña debe tener entre 6 y 30 caracteres.", "error")
            return redirect(url_for("cuenta"))
        if nueva_password != confirmar_password:
            flash("La nueva contraseña y su confirmación no coinciden.", "error")
            return redirect(url_for("cuenta"))

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            "SELECT id_usuario, contraseña FROM usuarios WHERE id_usuario = %s LIMIT 1",
            (session["id_usuario"],),
        )
        usuario = cursor.fetchone()

        if usuario is None:
            session.clear()
            flash("No se encontró tu usuario. Inicia sesión nuevamente.", "error")
            return redirect(url_for("login"))

        if actualizar_pwd and not _verify_password(usuario["contraseña"], password_actual):
            flash("La contraseña actual es incorrecta.", "error")
            return redirect(url_for("cuenta"))

        if actualizar_tel and actualizar_pwd:
            cursor.execute(
                "UPDATE usuarios SET telefono = %s, contraseña = %s WHERE id_usuario = %s",
                (telefono, generate_password_hash(nueva_password), session["id_usuario"]),
            )
            msg = "Teléfono y contraseña actualizados correctamente."
        elif actualizar_tel:
            cursor.execute(
                "UPDATE usuarios SET telefono = %s WHERE id_usuario = %s",
                (telefono, session["id_usuario"]),
            )
            msg = "Teléfono actualizado correctamente."
        else:
            cursor.execute(
                "UPDATE usuarios SET contraseña = %s WHERE id_usuario = %s",
                (generate_password_hash(nueva_password), session["id_usuario"]),
            )
            msg = "Contraseña actualizada correctamente."

        conn.commit()
        flash(msg, "success")
        return redirect(url_for("cuenta"))

    except mysql.connector.Error:
        if conn is not None:
            conn.rollback()
        app.logger.exception("Error al actualizar cuenta")
        flash("No fue posible actualizar tu cuenta. Inténtalo de nuevo.", "error")
        return redirect(url_for("cuenta"))
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


# ─────────────────────────────────────────────
#  CUENTA: MIS PREFERENCIAS (SOLO CLIENTE)
# ─────────────────────────────────────────────
@app.route("/cuenta/preferencias", methods=["POST"])
@role_required(ROL_CLIENTE)
def cuenta_preferencias():
    """Reemplaza las preferencias del cliente en sesión por las marcadas en el formulario.

    Sin casillas marcadas se eliminan todas las preferencias (el inicio vuelve al catálogo general).
    """
    seleccion_raw = request.form.getlist("preferencias")
    if any(not valor.isdigit() for valor in seleccion_raw):
        flash("Se recibió una preferencia no válida. No se guardaron cambios.", "error")
        return redirect(url_for("cuenta") + "#mis-preferencias")
    seleccion = {int(valor) for valor in seleccion_raw}  # set: evita duplicados

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        validos = {row["id_tipo_interes"] for row in _load_interest_catalog(cursor)}
        if not seleccion <= validos:
            flash("Se recibió una preferencia que no existe en el catálogo. No se guardaron cambios.", "error")
            return redirect(url_for("cuenta") + "#mis-preferencias")

        if conn.in_transaction:
            conn.commit()
        conn.start_transaction()
        cursor.execute(
            "DELETE FROM intereses_usuario WHERE id_usuario = %s",
            (session["id_usuario"],),
        )
        for id_tipo_interes in sorted(seleccion):
            cursor.execute(
                """INSERT INTO intereses_usuario (id_usuario, id_tipo_interes)
                   VALUES (%s, %s)""",
                (session["id_usuario"], id_tipo_interes),
            )
        conn.commit()

        if seleccion:
            flash("Tus preferencias se guardaron.", "success")
        else:
            flash("Quitaste todas tus preferencias. Ahora ves el catálogo general.", "success")
        return redirect(url_for("inicio"), code=303)

    except mysql.connector.Error:
        if conn is not None:
            conn.rollback()
        app.logger.exception("Error al guardar preferencias")
        flash("No fue posible guardar tus preferencias. Inténtalo de nuevo.", "error")
        return redirect(url_for("cuenta") + "#mis-preferencias")
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    app.run(debug=True)

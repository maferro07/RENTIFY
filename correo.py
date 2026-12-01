# Conecta el proveedor real en .env con MAIL_SERVER, MAIL_PORT, las credenciales
# SMTP y un remitente verificado en MAIL_FROM. Activa MAIL_ENABLED=true al terminar.
# El transporte SMTP está en enviar_correo_consulta si el proveedor requiere su propia API.
import smtplib
import ssl
from email.message import EmailMessage

from flask import current_app

from config import MAIL_ENABLED, MAIL_FROM, MAIL_PASSWORD, MAIL_PORT, MAIL_SERVER, MAIL_USERNAME


def enviar_correo_consulta(consulta: dict, arrendador: dict) -> bool:
    """Devuelve True cuando SMTP acepta el mensaje para el arrendador."""
    if not MAIL_ENABLED:
        current_app.logger.info(
            "Se enviaría un correo para la consulta %s de la publicación %s.",
            consulta["id"], consulta["id_publicacion"],
        )
        return False

    destinatario = (arrendador.get("correo") or "").strip()
    if not destinatario or not MAIL_SERVER or not MAIL_FROM:
        current_app.logger.warning(
            "Correo omitido para la consulta %s por falta de destinatario o configuración SMTP.", consulta["id"],
        )
        return False

    mensaje = EmailMessage()
    mensaje["From"] = MAIL_FROM
    mensaje["To"] = destinatario
    mensaje["Reply-To"] = consulta["correo"]
    mensaje["Subject"] = f"Nueva consulta de RENTIFY sobre la publicación #{consulta['id_publicacion']}"
    mensaje.set_content(
        f"Nombre: {consulta['nombre']}\n"
        f"Correo: {consulta['correo']}\n"
        f"Teléfono: {consulta['telefono'] or 'No proporcionado'}\n\n"
        f"{consulta['mensaje']}"
    )

    contexto = ssl.create_default_context()
    conexion = (
        smtplib.SMTP_SSL(MAIL_SERVER, MAIL_PORT, timeout=5, context=contexto)
        if MAIL_PORT == 465
        else smtplib.SMTP(MAIL_SERVER, MAIL_PORT, timeout=5)
    )
    with conexion as servidor:
        if MAIL_PORT != 465:
            servidor.starttls(context=contexto)
        if MAIL_USERNAME:
            servidor.login(MAIL_USERNAME, MAIL_PASSWORD)
        rechazados = servidor.send_message(mensaje, from_addr=MAIL_FROM, to_addrs=[destinatario])
    return not rechazados

import smtplib
import ssl
from email.errors import MessageError
from email.message import EmailMessage

from config import SMTP_FROM, SMTP_HOST, SMTP_PASSWORD, SMTP_PORT, SMTP_USER


def enviar_consulta(destinatario: str | None, id_publicacion: int, consulta: dict) -> bool:
    if not destinatario or not SMTP_HOST or not SMTP_FROM:
        return False
    try:
        contexto = ssl.create_default_context()
        mensaje = EmailMessage()
        mensaje["From"] = SMTP_FROM
        mensaje["To"] = destinatario
        mensaje["Reply-To"] = consulta["correo"]
        mensaje["Subject"] = f"Nueva consulta de RENTIFY sobre la publicación #{id_publicacion}"
        mensaje.set_content(
            f"Nombre: {consulta['nombre']}\n"
            f"Correo: {consulta['correo']}\n"
            f"Teléfono: {consulta['telefono'] or 'No proporcionado'}\n\n"
            f"{consulta['mensaje']}"
        )
        conexion = (
            smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=5, context=contexto)
            if SMTP_PORT == 465
            else smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=5)
        )
        with conexion as servidor:
            if SMTP_PORT != 465:
                servidor.starttls(context=contexto)
            if SMTP_USER:
                servidor.login(SMTP_USER, SMTP_PASSWORD)
            servidor.send_message(mensaje, from_addr=SMTP_FROM, to_addrs=[destinatario])
    except (OSError, MessageError, ValueError):
        return False
    return True

const formularioContacto = document.getElementById('formContactoDetalle');

if (formularioContacto) {
    const campos = formularioContacto.elements;
    const enviar = formularioContacto.querySelector('button[type="submit"]');
    const estado = document.getElementById('detalleContactoEstado');
    const aviso = document.getElementById('detalleContactoError');
    let enviando = false;
    let ultimoEnvio = null;

    function leerContacto() {
        const telefono = campos.telefono.value.trim();
        const internacional = telefono.startsWith('+');
        const digitos = telefono.replace(/[^0-9]/g, '');
        return {
            nombre: campos.nombre.value.trim(),
            correo: campos.correo.value.trim(),
            telefono: telefono ? '+' + (internacional ? '' : campos.pais.value) + digitos : '',
            mensaje: campos.mensaje.value.trim(),
        };
    }

    function mostrarError(campo, mensaje = '') {
        const salida = document.getElementById(campo.getAttribute('aria-describedby'));
        salida.textContent = mensaje;
        salida.hidden = !mensaje;
        if (mensaje) campo.setAttribute('aria-invalid', 'true');
        else campo.removeAttribute('aria-invalid');
    }

    function validarContacto(datos) {
        const errores = {};
        if (!datos.nombre) errores.nombre = 'Escribe tu nombre.';
        if (!datos.correo) errores.correo = 'Escribe tu correo electrónico.';
        else if (campos.correo.validity.typeMismatch || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(datos.correo)) {
            errores.correo = 'Escribe un correo electrónico válido.';
        }
        if (!datos.mensaje) errores.mensaje = 'Escribe un mensaje.';
        const telefono = campos.telefono.value.trim();
        if (telefono && !campos.pais.value && !telefono.startsWith('+')) {
            errores.telefono = 'Incluye el código de país con + antes del número.';
        } else if (telefono && (!/^\+?[0-9 ()-]+$/.test(telefono)
            || !/^\+[1-9][0-9]{9,14}$/.test(datos.telefono)
            || (!telefono.startsWith('+') && ['52', '1'].includes(campos.pais.value) && telefono.replace(/[^0-9]/g, '').length !== 10))) {
            errores.telefono = 'Escribe un número válido o déjalo vacío.';
        }
        return errores;
    }

    function mostrarErrores(errores) {
        const nombres = ['nombre', 'correo', 'telefono', 'mensaje'];
        nombres.forEach((nombre) => mostrarError(campos[nombre], errores[nombre]));
        const primero = nombres.find((nombre) => errores[nombre]);
        if (primero) campos[primero].focus();
    }

    function actualizarBoton() {
        enviar.disabled = enviando || ultimoEnvio === JSON.stringify(leerContacto());
    }

    formularioContacto.addEventListener('input', (evento) => {
        const campo = evento.target === campos.pais ? campos.telefono : evento.target;
        if (campo.hasAttribute('aria-describedby')) mostrarError(campo);
        actualizarBoton();
    });

    formularioContacto.addEventListener('submit', async (evento) => {
        evento.preventDefault();
        const datos = leerContacto();
        const huella = JSON.stringify(datos);
        if (enviando || ultimoEnvio === huella) return;

        estado.textContent = '';
        aviso.textContent = '';
        const errores = validarContacto(datos);
        mostrarErrores(errores);
        if (Object.keys(errores).length) return;

        enviando = true;
        actualizarBoton();
        campos.camposContactoDetalle.disabled = true;
        enviar.textContent = 'Enviando…';
        try {
            const respuesta = await fetch(formularioContacto.action, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': campos.csrf_token.value },
                body: huella,
            });
            const contenido = await respuesta.json();
            if (respuesta.status === 201) {
                ultimoEnvio = huella;
                estado.textContent = contenido.correo_enviado === true
                    ? 'Mensaje enviado. El arrendador te contactará por correo o teléfono.'
                    : 'Mensaje registrado';
                estado.focus();
            } else {
                campos.camposContactoDetalle.disabled = false;
                if (contenido.errores) mostrarErrores(contenido.errores);
                else aviso.textContent = contenido.error || 'No se pudo guardar el mensaje. Inténtalo de nuevo.';
            }
        } catch {
            aviso.textContent = 'No se pudo confirmar el envío. Tu mensaje sigue aquí.';
        } finally {
            enviando = false;
            campos.camposContactoDetalle.disabled = false;
            enviar.textContent = 'Enviar mensaje';
            actualizarBoton();
        }
    });
}

const verTelefono = document.getElementById('detalleVerTelefono');
if (verTelefono) {
    const avisoTelefono = document.getElementById('detalleEstadoTelefono');
    const loginTelefono = document.getElementById('detalleLoginTelefono');
    const whatsappInvitado = document.getElementById('detalleWhatsApp');

    function pedirSesionTelefono() {
        loginTelefono.hidden = false;
        loginTelefono.querySelector('a').focus();
    }

    whatsappInvitado?.addEventListener('click', pedirSesionTelefono);
    verTelefono.addEventListener('click', async () => {
        if (verTelefono.dataset.visible === 'true' || verTelefono.disabled) return;
        verTelefono.disabled = true;
        avisoTelefono.textContent = '';
        try {
            const respuesta = await fetch(verTelefono.dataset.url);
            if (respuesta.status === 401) {
                pedirSesionTelefono();
                return;
            }
            const datos = await respuesta.json();
            if (respuesta.ok && datos.telefono) {
                verTelefono.textContent = datos.telefono;
                verTelefono.dataset.visible = 'true';
                avisoTelefono.textContent = 'Teléfono disponible: ' + datos.telefono;
            } else {
                avisoTelefono.textContent = datos.error || 'No se pudo consultar el teléfono.';
            }
        } catch {
            avisoTelefono.textContent = 'No se pudo consultar el teléfono. Inténtalo de nuevo.';
        } finally {
            verTelefono.disabled = false;
        }
    });
}

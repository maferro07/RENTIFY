const confirmacionEstatus = document.getElementById('confirmar-estatus');

if (confirmacionEstatus) {
    const dialogoMotivo = document.getElementById('motivo-baja');
    const dialogoDescarte = document.getElementById('descartar-motivo');
    const formulario = document.getElementById('formulario-motivo');
    const motivo = formulario.elements.motivo;
    const comentario = formulario.elements.comentario;
    const aceptar = document.getElementById('aceptar-confirmacion');
    const cancelar = document.getElementById('cancelar-confirmacion');
    const confirmarBaja = document.getElementById('confirmar-baja');
    const cancelarMotivo = document.getElementById('cancelar-motivo');
    const cerrarMotivo = document.getElementById('cerrar-motivo');
    const seguirEditando = document.getElementById('seguir-motivo');
    const contador = document.getElementById('contador-comentario');
    const errorConfirmacion = document.getElementById('confirmar-estatus-error');
    const errorGuardado = document.getElementById('guardar-estatus-error');
    const aviso = document.getElementById('aviso-estatus');
    let tarjeta;
    let botonOrigen;
    let accion;
    let dialogoAbierto;
    let focoMotivo;
    let enviando = false;
    let temporizador;

    function mostrarDialogo(dialogo, foco) {
        dialogoAbierto?.close();
        dialogoAbierto = dialogo;
        dialogo.showModal();
        foco.focus();
    }

    function cerrarDialogo(foco = botonOrigen) {
        dialogoAbierto.close();
        dialogoAbierto = null;
        foco.focus();
    }

    function mostrarError(campo, mensaje = '') {
        document.getElementById(`error-${campo.name}`).textContent = mensaje;
        campo.classList.toggle('is-invalid', Boolean(mensaje));
        if (mensaje) {
            campo.setAttribute('aria-invalid', 'true');
        } else {
            campo.removeAttribute('aria-invalid');
        }
    }

    function mostrarErrorGeneral(elemento, mensaje = '') {
        elemento.textContent = mensaje;
        elemento.hidden = !mensaje;
    }

    function sincronizarMotivo() {
        contador.textContent = `${comentario.value.length}/${comentario.maxLength}`;
        comentario.required = motivo.value === 'otro';
        const motivoValido = motivo.value && [...motivo.options].some((opcion) => opcion.value === motivo.value);
        const comentarioValido = comentario.value.length <= comentario.maxLength
            && (!comentario.required || comentario.value.trim());
        confirmarBaja.disabled = enviando || !motivoValido || !comentarioValido;
    }

    function cancelarFormulario() {
        if (enviando) return;
        if (!motivo.value && !comentario.value) {
            cerrarDialogo();
            return;
        }
        focoMotivo = document.activeElement;
        mostrarDialogo(dialogoDescarte, seguirEditando);
    }

    function volverAlMotivo() {
        const focoValido = formulario.contains(focoMotivo) || focoMotivo === cerrarMotivo;
        mostrarDialogo(dialogoMotivo, focoValido ? focoMotivo : motivo);
    }

    function establecerEnvio(valor) {
        enviando = valor;
        for (const control of [aceptar, cancelar, cancelarMotivo, cerrarMotivo, motivo, comentario]) {
            control.disabled = valor;
        }
        sincronizarMotivo();
    }

    function actualizarTarjeta({ activa, motivo: razon }) {
        tarjeta.classList.toggle('opacity-75', !activa);
        tarjeta.classList.toggle('bg-light', !activa);
        tarjeta.querySelector('[data-insignia-publicada]').hidden = !activa;
        tarjeta.querySelector('[data-insignia-baja]').hidden = activa;
        tarjeta.querySelector('[data-acciones-publicada]').hidden = !activa;
        tarjeta.querySelector('[data-acciones-baja]').hidden = activa;
        const lineaMotivo = tarjeta.querySelector('[data-motivo-baja]');
        lineaMotivo.textContent = !activa && razon ? `Motivo: ${razon}` : '';
        lineaMotivo.hidden = activa || !razon;

        cerrarDialogo(tarjeta.querySelector(`[data-cambio-estatus="${activa ? 'baja' : 'reactivar'}"]`));
        window.clearTimeout(temporizador);
        aviso.className = 'alert alert-success mb-4';
        aviso.textContent = activa ? 'Publicación reactivada' : 'Publicación dada de baja';
        temporizador = window.setTimeout(() => {
            aviso.textContent = '';
            aviso.className = '';
        }, 4500);
    }

    async function guardarEstatus() {
        if (enviando) return;
        const errorGeneral = accion === 'baja' ? errorGuardado : errorConfirmacion;
        const datos = new URLSearchParams({ accion, csrf_token: formulario.elements.csrf_token.value });
        if (accion === 'baja') {
            datos.set('motivo', motivo.value);
            datos.set('comentario', comentario.value);
            mostrarError(motivo);
            mostrarError(comentario);
        }
        mostrarErrorGeneral(errorGeneral);
        establecerEnvio(true);

        let respuesta;
        let resultado;
        try {
            respuesta = await fetch(tarjeta.dataset.estatusUrl, {
                method: 'POST',
                headers: { Accept: 'application/json' },
                body: datos,
            });
            resultado = await respuesta.json();
        } catch {
            resultado = { error: 'No fue posible guardar el cambio de estatus. Inténtalo de nuevo.' };
        } finally {
            establecerEnvio(false);
        }
        if (respuesta?.ok && typeof resultado?.activa === 'boolean') {
            actualizarTarjeta(resultado);
            return;
        }
        if (resultado?.errores && accion === 'baja') {
            mostrarError(motivo, resultado.errores.motivo);
            mostrarError(comentario, resultado.errores.comentario);
            (resultado.errores.motivo ? motivo : comentario).focus();
            return;
        }
        mostrarErrorGeneral(errorGeneral, resultado?.error || 'No fue posible guardar el cambio de estatus.');
        errorGeneral.focus();
    }

    document.querySelectorAll('[data-cambio-estatus]').forEach((boton) => {
        boton.addEventListener('click', () => {
            botonOrigen = boton;
            tarjeta = boton.closest('[data-estatus-url]');
            accion = boton.dataset.cambioEstatus;
            const esBaja = accion === 'baja';
            document.getElementById('confirmar-estatus-titulo').textContent = esBaja ? 'Confirmar baja de publicación' : 'Reactivar publicación';
            document.getElementById('confirmar-estatus-publicacion').textContent = tarjeta.dataset.titulo;
            document.getElementById('confirmar-estatus-texto').textContent = esBaja
                ? "¿Estás seguro de cambiar el estatus de esta publicación a 'Dada de baja'? Dejará de mostrarse en el catálogo público, pero se conservará tu historial."
                : '¿Quieres volver a publicar este departamento? Volverá a mostrarse en el catálogo público.';
            aceptar.textContent = esBaja ? 'Sí, continuar' : 'Sí, reactivar';
            mostrarErrorGeneral(errorConfirmacion);
            mostrarDialogo(confirmacionEstatus, cancelar);
        });
    });

    cancelar.addEventListener('click', () => cerrarDialogo());
    aceptar.addEventListener('click', () => {
        if (accion === 'reactivar') {
            guardarEstatus();
            return;
        }
        formulario.reset();
        mostrarError(motivo);
        mostrarError(comentario);
        mostrarErrorGeneral(errorGuardado);
        sincronizarMotivo();
        document.getElementById('motivo-baja-publicacion').textContent = tarjeta.dataset.titulo;
        mostrarDialogo(dialogoMotivo, motivo);
    });
    motivo.addEventListener('change', () => {
        mostrarError(motivo);
        mostrarError(comentario, motivo.value === 'otro' && !comentario.value.trim()
            ? 'Escribe un comentario cuando el motivo sea «Otro».' : '');
        sincronizarMotivo();
    });
    comentario.addEventListener('input', () => {
        mostrarError(comentario, motivo.value === 'otro' && !comentario.value.trim()
            ? 'Escribe un comentario cuando el motivo sea «Otro».' : '');
        sincronizarMotivo();
    });
    formulario.addEventListener('submit', (evento) => {
        evento.preventDefault();
        if (!confirmarBaja.disabled) guardarEstatus();
    });

    cancelarMotivo.addEventListener('click', cancelarFormulario);
    cerrarMotivo.addEventListener('click', cancelarFormulario);
    seguirEditando.addEventListener('click', volverAlMotivo);
    document.getElementById('aceptar-descarte').addEventListener('click', () => {
        formulario.reset();
        cerrarDialogo();
    });

    for (const [dialogo, alCancelar] of [
        [confirmacionEstatus, () => cerrarDialogo()],
        [dialogoMotivo, cancelarFormulario],
        [dialogoDescarte, volverAlMotivo],
    ]) {
        dialogo.addEventListener('cancel', (evento) => {
            evento.preventDefault();
            if (!enviando) alCancelar();
        });
        dialogo.addEventListener('keydown', (evento) => {
            if (evento.key !== 'Tab') return;
            const controles = [...dialogo.querySelectorAll('button:enabled, select:enabled, textarea:enabled')];
            const primero = controles[0];
            const ultimo = controles.at(-1);
            if (!primero || document.activeElement === (evento.shiftKey ? primero : ultimo)) {
                evento.preventDefault();
                (evento.shiftKey ? ultimo : primero)?.focus();
            }
        });
    }
}

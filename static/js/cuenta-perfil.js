const avisoPerfil = document.querySelector('[data-perfil-guardado]');
if (avisoPerfil) {
    window.setTimeout(() => avisoPerfil.remove(), 4500);
}

const formularioPerfil = document.getElementById('perfil-form');
if (formularioPerfil) {
    const campos = [...formularioPerfil.querySelectorAll('[data-original]')];
    const cancelar = document.getElementById('perfil-cancelar');
    const dialogo = document.getElementById('perfil-descartar');
    const seguir = document.getElementById('perfil-seguir');
    const descartar = document.getElementById('perfil-confirmar-descarte');

    function mensajeDeError(campo) {
        const valor = campo.value.trim();
        switch (campo.name) {
            case 'nombres':
                return !valor || valor.length > 45
                    ? 'El nombre es obligatorio y debe tener máximo 45 caracteres.' : '';
            case 'apellidos':
                return !valor || valor.length > 45
                    ? 'Los apellidos son obligatorios y deben tener máximo 45 caracteres.' : '';
            case 'correo':
                return campo.validity.typeMismatch || valor.length > 60 || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(valor)
                    ? 'Ingresa un correo electrónico válido (máximo 60 caracteres).' : '';
            case 'telefono':
                return valor && !/^[0-9]{10,15}$/.test(valor)
                    ? 'Ingresa un número de teléfono válido (10 a 15 dígitos).' : '';
            case 'fecha_nacimiento': {
                if (!valor || campo.validity.badInput) return 'Ingresa una fecha de nacimiento válida.';
                if (campo.validity.rangeOverflow) return 'La fecha de nacimiento no puede ser futura.';
                const [anio, mes, dia] = valor.split('-').map(Number);
                const [anioActual, mesActual, diaActual] = campo.max.split('-').map(Number);
                const faltaCumple = mes > mesActual || (mes === mesActual && dia > diaActual);
                return anioActual - anio - Number(faltaCumple) < 18 ? 'Debes tener al menos 18 años.' : '';
            }
        }
        return '';
    }

    function mostrarError(campo, mensaje) {
        document.getElementById(`${campo.id}-error`).textContent = mensaje;
        campo.classList.toggle('is-invalid', Boolean(mensaje));
        if (mensaje) {
            campo.setAttribute('aria-invalid', 'true');
        } else {
            campo.removeAttribute('aria-invalid');
        }
    }

    formularioPerfil.noValidate = true;
    formularioPerfil.addEventListener('submit', (evento) => {
        let primerError;
        for (const campo of campos) {
            const mensaje = mensajeDeError(campo);
            mostrarError(campo, mensaje);
            if (mensaje) primerError ??= campo;
        }
        if (primerError) {
            evento.preventDefault();
            primerError.focus();
        }
    });

    for (const campo of campos) {
        campo.addEventListener('input', () => {
            if (campo.hasAttribute('aria-invalid')) mostrarError(campo, mensajeDeError(campo));
        });
    }
    formularioPerfil.querySelector('[aria-invalid="true"]')?.focus();

    cancelar.addEventListener('click', (evento) => {
        if (campos.some((campo) => campo.validity.badInput || campo.value !== campo.dataset.original)) {
            evento.preventDefault();
            dialogo.showModal();
        }
    });
    function cerrarDialogo() {
        dialogo.close();
        cancelar.focus();
    }
    seguir.addEventListener('click', cerrarDialogo);
    dialogo.addEventListener('cancel', (evento) => {
        evento.preventDefault();
        cerrarDialogo();
    });
    dialogo.addEventListener('keydown', (evento) => {
        if (evento.key !== 'Tab') return;
        const limite = evento.shiftKey ? seguir : descartar;
        if (document.activeElement === limite) {
            evento.preventDefault();
            (evento.shiftKey ? descartar : seguir).focus();
        }
    });
    descartar.addEventListener('click', () => {
        for (const campo of campos) campo.value = campo.dataset.original;
        window.location.assign(cancelar.href);
    });
}

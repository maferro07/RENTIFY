const contadorFavoritos = document.querySelector('[data-contador-favoritos]');

if (contadorFavoritos) {
    const estadoFavoritos = document.getElementById('estadoFavoritos');
    const deshacerFavorito = document.getElementById('deshacerFavorito');
    const listaFavoritos = document.getElementById('listaFavoritos');
    const favoritosVacios = document.getElementById('favoritosVacios');
    const quitados = [];
    const canalFavoritos = typeof BroadcastChannel === 'function'
        ? new BroadcastChannel('rentify-favoritos-' + contadorFavoritos.dataset.contadorFavoritos)
        : null;
    let procesando = false;

    function actualizarContador(total) {
        if (!Number.isInteger(total) || total < 0) return;
        contadorFavoritos.querySelector('.catalog-count').textContent = total;
        contadorFavoritos.setAttribute('aria-label', 'Favoritos (' + total + ')');
    }

    canalFavoritos?.addEventListener('message', (evento) => actualizarContador(evento.data));

    async function cambiarFavorito(formulario, guardar, boton) {
        if (procesando) return;
        procesando = true;
        boton.setAttribute('aria-disabled', 'true');

        const corazon = formulario.querySelector('.catalog-heart');
        const tarjeta = formulario.closest('[data-tarjeta-favorita]');
        const url = guardar ? formulario.dataset.favoritoAgregar : formulario.dataset.favoritoQuitar;
        try {
            const respuesta = await fetch(url, {
                method: 'POST',
                headers: { Accept: 'application/json' },
                body: new FormData(formulario),
            });
            const datos = await respuesta.json().catch(() => null);
            if (!respuesta.ok || datos?.guardado !== guardar) {
                throw new Error(datos?.error || 'No se pudo actualizar el favorito. Inténtalo de nuevo.');
            }

            actualizarContador(datos.total);
            canalFavoritos?.postMessage(datos.total);
            corazon.setAttribute('aria-pressed', String(guardar));
            formulario.action = guardar ? formulario.dataset.favoritoQuitar : formulario.dataset.favoritoAgregar;
            formulario.dispatchEvent(new Event('favorito:cambiado', { bubbles: true }));

            if (tarjeta) {
                tarjeta.hidden = !guardar;
                if (guardar) quitados.pop();
                else quitados.push(formulario);
                listaFavoritos.hidden = !listaFavoritos.querySelector('[data-tarjeta-favorita]:not([hidden])');
                favoritosVacios.hidden = !listaFavoritos.hidden;
                deshacerFavorito.hidden = !quitados.length;
                (guardar ? corazon : deshacerFavorito).focus();
            }
            estadoFavoritos.dataset.error = 'false';
            estadoFavoritos.textContent = guardar
                ? (tarjeta ? 'Restaurado en favoritos' : 'Guardado en favoritos')
                : 'Quitado de favoritos';
        } catch (error) {
            estadoFavoritos.dataset.error = 'true';
            estadoFavoritos.textContent = error instanceof TypeError
                ? 'No se pudo conectar. Inténtalo de nuevo.'
                : error.message;
        } finally {
            procesando = false;
            boton.removeAttribute('aria-disabled');
        }
    }

    document.addEventListener('submit', (evento) => {
        const formulario = evento.target.closest('[data-favorito-agregar]');
        if (!formulario) return;
        evento.preventDefault();
        const corazon = formulario.querySelector('.catalog-heart');
        cambiarFavorito(formulario, corazon.getAttribute('aria-pressed') !== 'true', corazon);
    });

    deshacerFavorito?.addEventListener('click', () => {
        const formulario = quitados.at(-1);
        if (formulario) cambiarFavorito(formulario, true, deshacerFavorito);
    });
}

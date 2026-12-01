const fotoPrincipal = document.getElementById('detalleFotoPrincipal');
if (fotoPrincipal) {
    const fotoVacia = document.getElementById('detalleFotoVacia');
    const cuenta = document.getElementById('detalleFotoCuenta');
    const miniaturas = [...document.querySelectorAll('[data-detalle-foto]')];

    function mostrarFotoVacia(mostrar) {
        fotoPrincipal.hidden = mostrar;
        fotoVacia.setAttribute('aria-hidden', String(!mostrar));
    }

    fotoPrincipal.addEventListener('load', () => mostrarFotoVacia(false));
    fotoPrincipal.addEventListener('error', () => mostrarFotoVacia(true));
    if (fotoPrincipal.complete && !fotoPrincipal.naturalWidth) mostrarFotoVacia(true);

    const titulo = document.querySelector('.detail-intro h1').textContent;
    miniaturas.forEach((boton, indice) => {
        const imagen = boton.querySelector('img');
        function mostrarMiniaturaVacia() {
            imagen.hidden = true;
            boton.querySelector('.detail-thumbnail-fallback').hidden = false;
        }

        imagen.addEventListener('error', mostrarMiniaturaVacia);
        if (imagen.complete && !imagen.naturalWidth) mostrarMiniaturaVacia();

        boton.addEventListener('click', () => {
            if (boton.getAttribute('aria-pressed') === 'true') return;
            document.querySelector('[data-detalle-foto][aria-pressed="true"]').setAttribute('aria-pressed', 'false');
            boton.setAttribute('aria-pressed', 'true');
            fotoPrincipal.alt = 'Foto ' + (indice + 1) + ' de ' + titulo;
            fotoPrincipal.src = imagen.src;
            cuenta.textContent = (indice + 1) + ' de ' + miniaturas.length;
            mostrarFotoVacia(fotoPrincipal.complete && !fotoPrincipal.naturalWidth);
        });
    });
}

const lienzoDetalle = document.getElementById('mapaDetalle');
if (lienzoDetalle) mostrarMapaDetalle(lienzoDetalle);

async function mostrarMapaDetalle(lienzo) {
    const estado = document.getElementById('estadoMapaDetalle');
    try {
        if (typeof L === 'undefined') throw new Error();
        const centro = await consultarCentroPostal(lienzo.dataset.centroUrl);
        if (!centro) throw new Error();

        lienzo.hidden = false;
        const mapa = L.map(lienzo, { scrollWheelZoom: false, zoomControl: false }).setView(centro, 13);
        L.control.zoom({ zoomInTitle: 'Acercar', zoomOutTitle: 'Alejar' }).addTo(mapa);
        L.circleMarker(centro, {
            radius: 34, color: '#a0193b', weight: 2, fillColor: '#dc5573', fillOpacity: 0.28, interactive: false,
        }).addTo(mapa);
        estado.hidden = true;
        agregarMapaBasePostal(mapa, lienzo.dataset.geoapifyKey).on('tileerror', () => {
            estado.textContent = 'No se pudo cargar parte del mapa base.';
            estado.hidden = false;
        });
    } catch {
        estado.textContent = 'Mapa no disponible para este código postal.';
    }
}

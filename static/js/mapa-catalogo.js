const lienzoCatalogo = document.getElementById('mapaCatalogo');
const estadoMapaCatalogo = document.getElementById('estadoMapaCatalogo');

if (lienzoCatalogo && (typeof L === 'undefined' || !L.markerClusterGroup)) {
    estadoMapaCatalogo.textContent = 'No se pudo cargar el mapa.';
} else if (lienzoCatalogo) {
    prepararMapaCatalogo();
}

function prepararMapaCatalogo() {
    const movil = matchMedia('(max-width: 767px)');
    const movimientoReducido = matchMedia('(prefers-reduced-motion: reduce)');
    const alternar = document.getElementById('alternarMapaCatalogo');
    const buscarZona = document.getElementById('buscarZonaMapa');
    const vistaPrevia = document.getElementById('vistaPreviaMapa');
    const fotoPrevia = document.getElementById('fotoVistaPreviaMapa');
    const detalle = document.getElementById('enlaceVistaPreviaMapa');
    const area = JSON.parse(lienzoCatalogo.dataset.area);
    const dinero = new Intl.NumberFormat('es-MX', { style: 'currency', currency: 'MXN', maximumFractionDigits: 0 });
    const tarjetas = [...document.querySelectorAll('[data-mapa-cp]')];
    let mapa;
    let grupos;
    let enPantallaCompleta = false;
    let ajustarVista = false;
    let seleccionado;
    let tilesConError = false;
    let centrosConError = false;
    let centrosCargados = false;
    const pines = [];

    function mostrarListaYDetalle(tarjeta, abrirDetalle = false) {
        const enlace = tarjeta.querySelector('.catalog-detail-trigger');
        if (abrirDetalle && enlace.getAttribute('aria-expanded') !== 'true') enlace.click();
        enlace.focus({ preventScroll: true });
        tarjeta.scrollIntoView({ block: 'center', behavior: movimientoReducido.matches ? 'instant' : 'smooth' });
    }

    function invalidarVista() {
        ajustarVista = true;
        mapa.invalidateSize({ pan: false });
        ajustarVista = false;
    }

    function cambiarVista(abrir, enfocar = false) {
        enPantallaCompleta = abrir && movil.matches;
        document.body.classList.toggle('catalog-map-fullscreen', enPantallaCompleta);
        alternar.textContent = enPantallaCompleta ? 'Lista' : 'Mapa';
        alternar.setAttribute('aria-expanded', String(enPantallaCompleta));
        if (!enPantallaCompleta) vistaPrevia.hidden = true;
        if (enPantallaCompleta || !movil.matches) {
            if (!mapa) {
                iniciar();
            } else {
                invalidarVista();
            }
        }
        if (enfocar) alternar.focus();
    }

    function informarResultados() {
        const avisos = [];
        if (centrosCargados && !tarjetas.length) avisos.push('No hay departamentos en esta búsqueda.');
        if (centrosCargados && tarjetas.length > pines.length) {
            const cantidad = tarjetas.length - pines.length;
            avisos.push(cantidad === 1 ? '1 departamento sin ubicación aproximada.' : cantidad + ' departamentos sin ubicación aproximada.');
        }
        if (centrosConError) avisos.push('No se pudieron consultar todos los códigos postales.');
        if (tilesConError) avisos.push('No se pudo cargar parte del mapa base.');
        estadoMapaCatalogo.textContent = avisos.join(' ');
        if (enPantallaCompleta) invalidarVista();
    }

    function resaltar() {
        const visibles = new Map();
        for (const pin of pines) {
            const activo = pin === seleccionado || pin.tarjeta.matches(':hover, :focus-within');
            const visible = grupos.getVisibleParent(pin.marcador);
            if (visible) visibles.set(visible, activo || visibles.get(visible));
            pin.tarjeta.classList.toggle('catalog-card-map-selected', pin === seleccionado);
        }
        for (const [marcador, activo] of visibles) {
            const elemento = marcador.getElement();
            if (!elemento) continue;
            elemento.classList.toggle('catalog-map-pin-active', Boolean(activo));
            marcador.setZIndexOffset(activo ? 1000 : 0);
            if (typeof marcador.getChildCount === 'function') {
                elemento.setAttribute('aria-label', marcador.getChildCount() + ' departamentos agrupados. Acercar mapa.');
            }
        }
    }

    function seleccionar(pin) {
        seleccionado = pin;
        if (enPantallaCompleta) {
            const foto = pin.tarjeta.querySelector('[data-foto-catalogo]:not([hidden])');
            if (foto) fotoPrevia.src = foto.currentSrc || foto.src;
            fotoPrevia.hidden = !foto;
            document.getElementById('precioVistaPreviaMapa').textContent =
                pin.tarjeta.querySelector('.catalog-price').textContent.trim();
            document.getElementById('coloniaVistaPreviaMapa').textContent =
                'Departamento en ' + pin.tarjeta.dataset.mapaColonia;
            detalle.href = '#' + pin.tarjeta.id;
            vistaPrevia.hidden = false;
            invalidarVista();
            detalle.focus({ preventScroll: true });
        } else {
            mostrarListaYDetalle(pin.tarjeta);
        }
        resaltar();
    }

    async function iniciar() {
        mapa = L.map(lienzoCatalogo, { scrollWheelZoom: false, minZoom: 2 }).setView([20.59, -100.39], 12);
        mapa.attributionControl.setPrefix(false);
        const clave = lienzoCatalogo.dataset.geoapifyKey;
        L.tileLayer('https://maps.geoapify.com/v1/tile/osm-bright/{z}/{x}/{y}.png?apiKey=' + encodeURIComponent(clave), {
            maxZoom: 20,
            attribution: '<a href="https://www.geoapify.com/">Geoapify</a> · © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
        }).on('tileerror', () => {
            tilesConError = true;
            informarResultados();
        }).addTo(mapa);

        grupos = L.markerClusterGroup({
            showCoverageOnHover: false,
            maxClusterRadius: 65,
            iconCreateFunction: (cluster) => L.divIcon({
                className: 'catalog-map-cluster',
                html: String(cluster.getChildCount()),
                iconSize: [44, 44],
            }),
        }).addTo(mapa);
        grupos.on('animationend spiderfied unspiderfied', resaltar);

        const codigos = [...new Set(tarjetas.map((tarjeta) => tarjeta.dataset.mapaCp))].filter((cp) => /^[0-9]{5}$/.test(cp));
        const centros = new Map();
        for (let indice = 0; indice < codigos.length; indice += 4) {
            const lote = codigos.slice(indice, indice + 4);
            await Promise.all(lote.map(async (codigo) => {
                try {
                    const ruta = lienzoCatalogo.dataset.centroUrl.replace(/00000$/, codigo);
                    const respuesta = await fetch(ruta, { signal: AbortSignal.timeout(7000) });
                    if (!respuesta.ok) throw new Error();
                    const datos = await respuesta.json();
                    if (Array.isArray(datos.centro) && datos.centro.length === 2 && datos.centro.every(Number.isFinite)) {
                        centros.set(codigo, datos.centro);
                    }
                } catch {
                    centrosConError = true;
                }
            }));
            if (indice + 4 < codigos.length) await new Promise((resolver) => setTimeout(resolver, 1000));
        }

        for (const tarjeta of tarjetas) {
            const centro = centros.get(tarjeta.dataset.mapaCp);
            if (!centro) continue;
            const precio = tarjeta.dataset.mapaPrecio;
            const importe = precio && Number.isFinite(Number(precio)) ? dinero.format(Number(precio)) : '';
            const etiqueta = 'Departamento en ' + tarjeta.dataset.mapaColonia + ', '
                + (importe ? importe + ' al mes' : 'precio sin registrar');
            const texto = document.createElement('span');
            texto.textContent = importe || '—';
            const marcador = L.marker(centro, {
                title: etiqueta,
                icon: L.divIcon({ className: 'catalog-map-pin', html: texto, iconSize: [88, 44], iconAnchor: [44, 22] }),
            });
            const pin = { tarjeta, marcador };
            pines.push(pin);
            marcador.on('click', () => seleccionar(pin));
            marcador.on('add', () => {
                const elemento = marcador.getElement();
                elemento.setAttribute('aria-label', etiqueta);
                elemento.classList.toggle('catalog-map-pin-saved', Boolean(tarjeta.querySelector('.catalog-heart[aria-pressed="true"]')));
            });
            for (const evento of ['pointerenter', 'pointerleave', 'focusin', 'focusout']) {
                tarjeta.addEventListener(evento, () => requestAnimationFrame(resaltar));
            }
        }
        grupos.addLayers(pines.map((pin) => pin.marcador));

        if (area) {
            const este = area.este < area.oeste ? area.este + 360 : area.este;
            mapa.fitBounds([[area.sur, area.oeste], [area.norte, este]], { animate: false });
        } else if (centros.size) {
            mapa.fitBounds(L.latLngBounds([...centros.values()]), { maxZoom: 15, padding: [48, 36], animate: false });
        }
        mapa.on('moveend', () => {
            if (!ajustarVista) buscarZona.hidden = false;
            resaltar();
        });
        centrosCargados = true;
        informarResultados();
        resaltar();
    }

    alternar.addEventListener('click', () => cambiarVista(!enPantallaCompleta, true));
    movil.addEventListener('change', () => cambiarVista(false));
    document.addEventListener('keydown', (evento) => {
        if (evento.key === 'Escape' && enPantallaCompleta) cambiarVista(false, true);
    });
    fotoPrevia.addEventListener('error', () => { fotoPrevia.hidden = true; });
    detalle.addEventListener('click', (evento) => {
        evento.preventDefault();
        cambiarVista(false);
        mostrarListaYDetalle(seleccionado.tarjeta, true);
    });
    lienzoCatalogo.addEventListener('keydown', (evento) => {
        const icono = evento.target.closest('.catalog-map-pin, .catalog-map-cluster');
        if (icono && (evento.key === 'Enter' || evento.key === ' ')) {
            evento.preventDefault();
            evento.stopPropagation();
            icono.click();
        }
    });
    buscarZona.addEventListener('click', () => {
        const bordes = mapa.getBounds();
        const oeste = bordes.getWest();
        const este = bordes.getEast();
        const envolver = (longitud) => ((longitud + 180) % 360 + 360) % 360 - 180;
        const mundo = este - oeste >= 360;
        const formulario = document.querySelector('.catalog-search');
        const consulta = new URLSearchParams(new FormData(formulario));
        consulta.set('norte', bordes.getNorth().toFixed(6));
        consulta.set('sur', bordes.getSouth().toFixed(6));
        consulta.set('este', mundo ? '180' : envolver(este).toFixed(6));
        consulta.set('oeste', mundo ? '-180' : envolver(oeste).toFixed(6));
        if (enPantallaCompleta) consulta.set('vista', 'mapa');
        window.location.assign(formulario.action + '?' + consulta.toString());
    });

    alternar.hidden = false;
    cambiarVista(lienzoCatalogo.dataset.vistaMapa === 'true');
}

const lienzoCatalogo = document.getElementById('mapaCatalogo');
const estadoMapaCatalogo = document.getElementById('estadoMapaCatalogo');

if (lienzoCatalogo && typeof L === 'undefined') {
    estadoMapaCatalogo.textContent = 'No se pudo cargar el mapa.';
} else if (lienzoCatalogo) {
    iniciarMapaCatalogo();
}

async function iniciarMapaCatalogo() {
    const clave = lienzoCatalogo.dataset.geoapifyKey;
    const tarjetas = [...document.querySelectorAll('[data-mapa-cp]')];
    const dinero = new Intl.NumberFormat('es-MX', { style: 'currency', currency: 'MXN', maximumFractionDigits: 0 });
    const mapa = L.map(lienzoCatalogo, { scrollWheelZoom: false }).setView([20.59, -100.39], 12);
    mapa.attributionControl.setPrefix(false);
    const pines = [];
    let seleccionado;
    let tilesConError = false;
    let centrosCargados = false;

    function informarResultados() {
        const avisos = [];
        const sinPin = tarjetas.length - pines.length;
        if (centrosCargados && !tarjetas.length) {
            avisos.push('No hay departamentos en esta búsqueda.');
        } else if (centrosCargados && sinPin) {
            avisos.push(sinPin === 1 ? '1 departamento sin ubicación aproximada.' : `${sinPin} departamentos sin ubicación aproximada.`);
        }
        if (tilesConError) avisos.push('No se pudo cargar parte del mapa base.');
        estadoMapaCatalogo.textContent = avisos.join(' ');
    }

    L.tileLayer(`https://maps.geoapify.com/v1/tile/osm-bright/{z}/{x}/{y}.png?apiKey=${encodeURIComponent(clave)}`, {
        maxZoom: 20,
        attribution: '<a href="https://www.geoapify.com/">Geoapify</a> · © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).on('tileerror', () => {
        tilesConError = true;
        informarResultados();
    }).addTo(mapa);

    function resaltar() {
        for (const pin of pines) {
            const activo = pin === seleccionado || pin.tarjeta.matches(':hover, :focus-within');
            pin.marcador.getElement().classList.toggle('catalog-map-pin-active', activo);
            pin.marcador.setZIndexOffset(activo ? 1000 : 0);
            pin.tarjeta.classList.toggle('catalog-card-map-selected', pin === seleccionado);
        }
    }

    const grupos = new Map();
    for (const tarjeta of tarjetas) {
        const codigo = tarjeta.dataset.mapaCp;
        if (!/^[0-9]{5}$/.test(codigo)) continue;
        if (!grupos.has(codigo)) grupos.set(codigo, []);
        grupos.get(codigo).push(tarjeta);
    }
    const codigos = [...grupos.keys()];
    const centros = new Map();
    for (let inicio = 0; inicio < codigos.length; inicio += 4) {
        const lote = codigos.slice(inicio, inicio + 4);
        const resultados = await Promise.all(lote.map((codigo) => centroCodigoPostal(codigo, clave)));
        lote.forEach((codigo, indice) => {
            if (resultados[indice]) centros.set(codigo, resultados[indice]);
        });
        if (inicio + 4 < codigos.length) await new Promise((resolver) => setTimeout(resolver, 1000));
    }

    for (const [codigo, grupo] of grupos) {
        const centro = centros.get(codigo);
        if (!centro) continue;
        grupo.forEach((tarjeta, indice) => {
            const precio = tarjeta.dataset.mapaPrecio;
            const importe = precio && Number.isFinite(Number(precio)) ? dinero.format(Number(precio)) : '';
            const etiqueta = `Departamento en ${tarjeta.dataset.mapaColonia}, ${importe ? `${importe} al mes` : 'precio sin registrar'}`;
            const texto = document.createElement('span');
            texto.textContent = importe || '—';
            const marcador = L.marker(centro, {
                keyboard: true,
                title: etiqueta,
                icon: L.divIcon({ className: 'catalog-map-pin', html: texto, iconSize: [88, 44], iconAnchor: [44, 22] }),
            }).addTo(mapa);
            const pin = { marcador, tarjeta, centro, indice, total: grupo.length };
            pines.push(pin);
            const elemento = marcador.getElement();
            elemento.setAttribute('aria-label', etiqueta);
            elemento.classList.toggle('catalog-map-pin-saved', Boolean(tarjeta.querySelector('.catalog-heart[aria-pressed="true"]')));
            marcador.on('click', () => {
                seleccionado = pin;
                tarjeta.scrollIntoView({
                    block: 'center',
                    behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
                });
                tarjeta.querySelector('.catalog-detail-trigger').focus({ preventScroll: true });
                resaltar();
            });
            elemento.addEventListener('keydown', (evento) => {
                if (evento.key === 'Enter' || evento.key === ' ') {
                    evento.preventDefault();
                    evento.stopPropagation();
                    marcador.fire('click');
                }
            });
            for (const evento of ['pointerenter', 'pointerleave', 'focusin', 'focusout']) {
                tarjeta.addEventListener(evento, () => requestAnimationFrame(resaltar));
            }
        });
    }

    function dimensionesGrupo(total) {
        const maxColumnas = Math.max(1, Math.floor((mapa.getSize().x - 16) / 94));
        const columnas = Math.min(maxColumnas, Math.ceil(Math.sqrt(total)));
        return { columnas, filas: Math.ceil(total / columnas) };
    }

    function separarPinesDelMismoCodigo() {
        const zoom = mapa.getZoom();
        for (const { marcador, centro, indice, total } of pines) {
            if (total === 1) continue;
            const { columnas, filas } = dimensionesGrupo(total);
            const fila = Math.floor(indice / columnas);
            const enFila = Math.min(columnas, total - fila * columnas);
            const dx = (indice % columnas - (enFila - 1) / 2) * 94;
            const dy = (fila - (filas - 1) / 2) * 48;
            marcador.setLatLng(mapa.unproject(mapa.project(centro, zoom).add([dx, dy]), zoom));
        }
    }

    if (pines.length) {
        const bordes = L.latLngBounds([...centros.values()]);
        const mayor = Math.max(...pines.map((pin) => pin.total));
        const { columnas, filas } = dimensionesGrupo(mayor);
        const espacio = mapa.getSize();
        const padding = [
            Math.min(52 + (columnas - 1) * 47, Math.max(0, (espacio.x - 32) / 2)),
            Math.min(44 + (filas - 1) * 24, Math.max(0, (espacio.y - 32) / 2)),
        ];
        mapa.fitBounds(bordes, { maxZoom: 15, padding, animate: false });
        mapa.on('zoomend resize', separarPinesDelMismoCodigo);
        separarPinesDelMismoCodigo();
        resaltar();
    }
    centrosCargados = true;
    informarResultados();
}

async function centroCodigoPostal(codigo, clave) {
    const entrada = `rentify:centro-postal:v1:${codigo}`;
    try {
        const cache = sessionStorage.getItem(entrada);
        if (cache !== null) {
            const centro = JSON.parse(cache);
            if (centro === null || (Array.isArray(centro) && centro.length === 2 && centroValido(...centro))) return centro;
        }
    } catch {
        // El mapa funciona también cuando el almacenamiento del navegador está deshabilitado.
    }

    try {
        const parametros = new URLSearchParams({
            postcode: codigo, country: 'México', filter: 'countrycode:mx',
            type: 'postcode', format: 'json', limit: '5', apiKey: clave,
        });
        const respuesta = await fetch(`https://api.geoapify.com/v1/geocode/search?${parametros}`, {
            signal: AbortSignal.timeout(7000),
        });
        if (!respuesta.ok) return null;
        const datos = await respuesta.json();
        if (!Array.isArray(datos?.results)) return null;
        const zona = datos.results.find((item) => item?.result_type === 'postcode' && item.country_code === 'mx'
            && String(item.postcode) === codigo && centroValido(item.lat, item.lon));
        const centro = zona ? [zona.lat, zona.lon] : null;
        try {
            sessionStorage.setItem(entrada, JSON.stringify(centro));
        } catch {
            // El centro sigue disponible para esta página.
        }
        return centro;
    } catch {
        return null;
    }
}

function centroValido(latitud, longitud) {
    return Number.isFinite(latitud) && Number.isFinite(longitud)
        && Math.abs(latitud) <= 90 && Math.abs(longitud) <= 180;
}

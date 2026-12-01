function agregarMapaBasePostal(mapa, clave) {
    mapa.attributionControl.setPrefix(false);
    const url = 'https://maps.geoapify.com/v1/tile/osm-bright/{z}/{x}/{y}.png?apiKey=' + encodeURIComponent(clave);
    return L.tileLayer(url, {
        maxZoom: 20,
        attribution: '<a href="https://www.geoapify.com/">Geoapify</a> · © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(mapa);
}

async function consultarCentroPostal(ruta) {
    const respuesta = await fetch(ruta, { signal: AbortSignal.timeout(7000) });
    if (!respuesta.ok) throw new Error('No se pudo consultar el centro postal.');
    const { centro } = await respuesta.json();
    return Array.isArray(centro) && centro.length === 2 && centro.every(Number.isFinite) ? centro : null;
}

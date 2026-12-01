const campoCodigoPostal = document.getElementById('filtroCodigoPostal');
const selectorColonia = document.getElementById('filtroColonia');
const estadoColonias = document.getElementById('estadoColonias');
const [opcionTodas, ...opcionesColonia] = selectorColonia.options;

function limitarColoniasPorCodigoPostal() {
    const codigo = campoCodigoPostal.value.trim();
    const codigoCompleto = /^[0-9]{5}$/.test(codigo);
    const disponibles = codigoCompleto
        ? opcionesColonia.filter((opcion) => opcion.dataset.codigoPostal === codigo)
        : opcionesColonia;
    const seleccionAnterior = selectorColonia.value;

    for (const opcion of disponibles) {
        opcion.hidden = false;
        opcion.disabled = false;
    }
    opcionTodas.textContent = codigoCompleto ? 'Todas las colonias de este CP' : 'Todas las colonias';
    selectorColonia.replaceChildren(opcionTodas, ...disponibles);
    selectorColonia.value = disponibles.some((opcion) => opcion.value === seleccionAnterior)
        ? seleccionAnterior
        : '';

    if (codigoCompleto && !disponibles.length) {
        estadoColonias.textContent = 'No hay colonias registradas con ese código postal.';
    } else if (codigo && !codigoCompleto) {
        estadoColonias.textContent = 'Escribe un código postal de 5 dígitos.';
    } else {
        estadoColonias.textContent = '';
    }
}

campoCodigoPostal.addEventListener('input', limitarColoniasPorCodigoPostal);
limitarColoniasPorCodigoPostal();

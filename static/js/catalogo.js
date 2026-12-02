document.querySelectorAll('[data-foto-catalogo]').forEach((imagen) => {
    function mostrarPlaceholder() {
        imagen.hidden = true;
    }

    imagen.addEventListener('error', mostrarPlaceholder, { once: true });
    if (imagen.complete && !imagen.naturalWidth) mostrarPlaceholder();
});

const ordenCatalogo = document.getElementById('buscar-orden');
ordenCatalogo?.addEventListener('change', () => ordenCatalogo.form.requestSubmit());

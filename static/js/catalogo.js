document.querySelectorAll('[data-foto-catalogo]').forEach((imagen) => {
    function mostrarPlaceholder() {
        imagen.hidden = true;
    }

    imagen.addEventListener('error', mostrarPlaceholder, { once: true });
    if (imagen.complete && !imagen.naturalWidth) mostrarPlaceholder();
});

const ordenCatalogo = document.getElementById('buscar-orden');
ordenCatalogo?.addEventListener('change', () => ordenCatalogo.form.requestSubmit());

const perfilCatalogo = document.getElementById('perfilCatalogo');
if (perfilCatalogo) {
    document.addEventListener('click', (evento) => {
        if (perfilCatalogo.open && !perfilCatalogo.contains(evento.target)) perfilCatalogo.open = false;
    });
    perfilCatalogo.addEventListener('keydown', (evento) => {
        if (evento.key === 'Escape' && perfilCatalogo.open) {
            perfilCatalogo.open = false;
            perfilCatalogo.querySelector('summary').focus();
        }
    });
}

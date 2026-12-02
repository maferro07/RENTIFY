const botonPerfil = document.getElementById('botonPerfil');
const menuPerfil = document.getElementById('menuPerfil');

if (botonPerfil && menuPerfil) {
    const opciones = [...menuPerfil.querySelectorAll('[role="menuitem"]')];

    function cerrarMenu(devolverFoco = false) {
        menuPerfil.hidden = true;
        botonPerfil.setAttribute('aria-expanded', 'false');
        if (devolverFoco) botonPerfil.focus();
    }

    function abrirMenu(indice = 0) {
        menuPerfil.hidden = false;
        botonPerfil.setAttribute('aria-expanded', 'true');
        opciones[indice].focus();
    }

    botonPerfil.addEventListener('click', () => {
        if (menuPerfil.hidden) abrirMenu();
        else cerrarMenu(true);
    });

    botonPerfil.addEventListener('keydown', (evento) => {
        if (evento.key === 'ArrowDown' || evento.key === 'ArrowUp') {
            evento.preventDefault();
            abrirMenu(evento.key === 'ArrowUp' ? opciones.length - 1 : 0);
        } else if (evento.key === 'Escape' && !menuPerfil.hidden) {
            evento.preventDefault();
            cerrarMenu(true);
        }
    });

    menuPerfil.addEventListener('keydown', (evento) => {
        if (evento.key === 'Tab' || evento.key === 'Escape') {
            if (evento.key === 'Escape') evento.preventDefault();
            cerrarMenu(true);
        } else if (evento.key === 'ArrowDown' || evento.key === 'ArrowUp') {
            evento.preventDefault();
            const actual = opciones.indexOf(document.activeElement);
            const paso = evento.key === 'ArrowDown' ? 1 : -1;
            opciones[(actual + paso + opciones.length) % opciones.length].focus();
        }
    });

    document.addEventListener('click', (evento) => {
        if (!menuPerfil.hidden && !menuPerfil.contains(evento.target) && !botonPerfil.contains(evento.target)) {
            cerrarMenu(menuPerfil.contains(document.activeElement));
        }
    });
}

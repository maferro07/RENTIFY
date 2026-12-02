# RENTIFY

RENTIFY es una aplicación web para buscar y publicar departamentos en renta en Querétaro. Permite encontrar inmuebles por colonia, código postal, precio y características, consultar su ubicación aproximada y contactar al arrendador desde el detalle del anuncio.

## Funciones principales

| Perfil | Funciones |
| --- | --- |
| Visitante | Explorar el catálogo, usar filtros, consultar el mapa y abrir el detalle de un departamento. |
| Cliente | Guardar departamentos en favoritos, quitarlos y deshacer esa acción desde **Mis favoritos**. |
| Vendedor | Publicar inmuebles, editar sus anuncios y dar de baja o reactivar publicaciones con historial. |

El detalle muestra la galería, las características del inmueble y un formulario de contacto. Las consultas quedan registradas en MySQL. El teléfono y el acceso a WhatsApp requieren iniciar sesión y dependen de que el arrendador tenga un número registrado.

El mapa muestra ubicaciones aproximadas por código postal. Las publicaciones externas sin coordenadas se conservan en el catálogo y aparecen sin pin.

## Capturas

Capturas de la aplicación con datos de prueba.

| Catálogo | Detalle de un departamento | Mis publicaciones |
| --- | --- | --- |
| [Ver catálogo](docs/capturas/catalogo.png) | [Ver detalle](docs/capturas/detalle.png) | [Ver gestión de anuncios](docs/capturas/mis-publicaciones.png) |

![Catálogo de RENTIFY con filtros y anuncios de muestra](docs/capturas/catalogo.png)

## Tecnologías

- **Aplicación web:** Python, Flask, Jinja y Bootstrap.
- **Base de datos:** MySQL 8.
- **Mapa:** Leaflet, con mapas y consulta de centros postales mediante Geoapify.
- **Importación opcional:** Apify para obtener anuncios externos de departamentos en renta.

## Ejecutar en Windows

1. Abre PowerShell en la carpeta del proyecto. Crea el entorno virtual e instala las dependencias. Para la primera configuración, copia el archivo de ejemplo:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   if (-not (Test-Path .\.env)) {
       Copy-Item .\.env.example .\.env
   }
   ```

2. En MySQL Workbench, prepara un esquema como `viviendas_proyecto_test`. Si está vacío, impórtale el respaldo inicial y aplica las migraciones en orden. Si ya tienes una base de RENTIFY, aplica solo las migraciones pendientes. [Guía de migraciones](migrations/README.md)
3. Edita tu `.env` con los datos de conexión a MySQL y una `SECRET_KEY` propia. La configuración de ejemplo está en el repositorio. Guarda tus claves y contraseñas solo en tu `.env` local. [Configuración de ejemplo](.env.example)
4. Inicia MySQL y ejecuta Flask:

   ```powershell
   .\.venv\Scripts\python.exe -m flask --app app run
   ```

5. Deja PowerShell abierto y entra a [RENTIFY en tu equipo](http://127.0.0.1:5000/). Para probar los permisos, registra una cuenta **Cliente** y otra **Vendedor**.

### Servicios opcionales

- **Mapa:** configura `GEOAPIFY_PUBLIC_API_KEY`. Si esa clave solo admite peticiones del navegador, configura también `GEOAPIFY_SERVER_API_KEY` para que Flask consulte los centros postales.
- **Importación:** configura `APIFY_TOKEN` y `APIFY_ACTOR_ID` para ejecutar el actor. Una corrida remota puede consumir saldo, incluso con `--simular`. Para reutilizar una corrida, puedes importar su JSON con `--desde-archivo`, sin llamar a Apify. [Guía de importación](migrations/README.md#importar-anuncios-de-apify)
- **Correo:** el envío SMTP está desactivado por defecto. Las consultas se guardan en MySQL con esa configuración.

## Base de datos y entrega

El respaldo inicial contiene el esquema de partida. Las migraciones agregan los cambios posteriores en orden. Para entregar un solo SQL actualizado, exporta el esquema después de aplicar las migraciones. Genera el diagrama EER desde ese mismo esquema en MySQL Workbench. El archivo del diagrama todavía está pendiente de agregar al repositorio. [Respaldo inicial](db_rentify_v7_sin_usuarios.sql) · [Migraciones](migrations/README.md)

## Recorrido para la presentación

1. **Catálogo.** Busca por colonia o código postal y aplica un filtro de precio o recámaras. Si el mapa está habilitado, revisa la ubicación aproximada.
2. **Detalle y favoritos.** Abre una tarjeta, muestra la galería y las características. Inicia sesión como cliente y guarda el anuncio. Abre **Mis favoritos** para mostrar el contador y la opción **Deshacer** al quitarlo.
3. **Gestión de anuncios.** Inicia sesión como vendedor y abre **Mis publicaciones**. Muestra cómo editar un anuncio y abrir la ventana para darlo de baja.

Antes de presentar, deja los anuncios que vas a mostrar guardados en MySQL y comprueba que el catálogo abre después de reiniciar Flask. El día de la presentación, inicia MySQL y Flask. Los anuncios guardados ya aparecerán sin ejecutar otra importación de Apify.

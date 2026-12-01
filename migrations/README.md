# Migraciones SQL de RENTIFY

El respaldo `db_rentify_v7_sin_usuarios.sql` contiene `DROP TABLE` y no incluye `CREATE DATABASE` ni `USE`.
Para conservar intacta la base `viviendas_proyecto`, usa un esquema separado para pruebas (por ejemplo `viviendas_proyecto_test`).

## A. Instalación limpia en base de pruebas separada

1. Crea y selecciona el esquema de pruebas:
   ```sql
   CREATE DATABASE IF NOT EXISTS viviendas_proyecto_test
     CHARACTER SET utf8mb4
     COLLATE utf8mb4_0900_ai_ci;
   USE viviendas_proyecto_test;
   ```
2. Importa el respaldo original sin modificarlo (`db_rentify_v7_sin_usuarios.sql`).
3. Ejecuta las migraciones incrementales en este orden exacto:
   1. `001_ampliar_contrasena_usuarios.sql`
   2. `002_publicaciones_campos_y_vigencia.sql`
   3. `003_catalogo_tipos_interes.sql`
   4. `004_favoritos_unicidad.sql`
   5. `005_intereses_usuario_unicidad.sql`
   6. `006_historial_estatus_publicaciones.sql`
   7. `007_detalles_inmuebles.sql`
   8. `008_catalogo_postal_queretaro.sql`
   9. `009_consultas_y_galerias.sql`

## B. Instalación existente con datos previos

Si ya cuentas con un esquema con datos previos (sin volver a importar el dump), respalda primero tu base y ejecuta únicamente las migraciones en orden sobre ese esquema:

1. `001_ampliar_contrasena_usuarios.sql` — amplía `usuarios.contraseña` a `VARCHAR(255)` para hashes de Werkzeug.
2. `002_publicaciones_campos_y_vigencia.sql` — agrega `titulo`, `descripcion`, `activa` y `fecha_publicacion` a `publicaciones` con valores por defecto compatibles.
3. `003_catalogo_tipos_interes.sql` — carga el catálogo inicial acotado de características (`Admite mascotas`, `Amueblado`, `Estacionamiento`, `Gimnasio`, `Elevador`) sin duplicar registros existentes.
4. `004_favoritos_unicidad.sql` — comprueba y depura posibles duplicados previos en `favoritos` antes de añadir la restricción única `(id_usuario, id_publicacion)`.
5. `005_intereses_usuario_unicidad.sql` — elimina posibles duplicados en `intereses_usuario` y añade la restricción única `(id_usuario, id_tipo_interes)` que respalda «Mis preferencias».
6. `006_historial_estatus_publicaciones.sql` — crea el historial de bajas y reactivaciones de publicaciones.
7. `007_detalles_inmuebles.sql` — añade campos opcionales de recámaras, baños, cajones y superficie construida. Carga los datos disponibles del CSV para 182 inmuebles del respaldo que coinciden de forma única por precio y coordenadas. El respaldo contiene 16 inmuebles con coincidencias ambiguas que conservan los detalles vacíos. La carga no crea publicaciones.
8. `008_catalogo_postal_queretaro.sql` — agrega los pares de asentamiento y código postal de `Santiago_de_Queretaro.xlsx`. Se conserva el catálogo anterior, incluidos los asentamientos que no figuran en la hoja. Si un mismo nombre aparece con códigos distintos, cada par se conserva como opción separada.
9. `009_consultas_y_galerias.sql` — crea las tablas de consultas y límites de envío. Agrega orden y portada a las fotos existentes, conservando las URLs y la primera foto de cada inmueble como portada. Ejecuta esta migración una vez antes de iniciar la versión nueva de Flask.

Ejecuta únicamente las migraciones pendientes, en orden. Si tu esquema ya tiene la 007, selecciona la base de RENTIFY y ejecuta el script completo de la 008 en la misma sesión. La 008 se puede ejecutar de nuevo sin agregar pares duplicados.

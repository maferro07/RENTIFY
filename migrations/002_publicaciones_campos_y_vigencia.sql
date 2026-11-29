-- Migración 002: Agregar título, descripción, vigencia (baja lógica) y fecha en publicaciones
-- Mantiene compatibilidad con filas previas mediante valores por defecto.

ALTER TABLE `publicaciones`
    ADD COLUMN `titulo` VARCHAR(120) NOT NULL DEFAULT '' AFTER `id_inmueble`,
    ADD COLUMN `descripcion` TEXT NULL AFTER `titulo`,
    ADD COLUMN `activa` TINYINT(1) NOT NULL DEFAULT 1 AFTER `descripcion`,
    ADD COLUMN `fecha_publicacion` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP AFTER `activa`;

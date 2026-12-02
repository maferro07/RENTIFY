-- Aplicar después de la migración 009. Puede volver a ejecutarse.
SELECT COUNT(CASE WHEN column_name = 'fuente' THEN 1 END),
       COUNT(CASE WHEN column_name = 'id_externo' THEN 1 END),
       COUNT(CASE WHEN column_name = 'url_original' THEN 1 END)
INTO @tiene_fuente, @tiene_id_externo, @tiene_url_original
FROM information_schema.columns
WHERE table_schema = DATABASE() AND table_name = 'publicaciones';

SET @cambios_origen = CONCAT_WS(', ',
    IF(@tiene_fuente = 0, 'ADD COLUMN fuente VARCHAR(120) NULL', NULL),
    IF(@tiene_id_externo = 0, 'ADD COLUMN id_externo VARCHAR(120) NULL', NULL),
    IF(@tiene_url_original = 0, 'ADD COLUMN url_original VARCHAR(512) NULL', NULL),
    IF(EXISTS (SELECT 1 FROM information_schema.statistics
               WHERE table_schema = DATABASE() AND table_name = 'publicaciones'
                 AND index_name = 'uq_publicaciones_origen'),
       NULL, 'ADD CONSTRAINT uq_publicaciones_origen UNIQUE (fuente, id_externo)')
);
SET @sql_origen = IF(@cambios_origen = '', 'DO 0', CONCAT('ALTER TABLE publicaciones ', @cambios_origen));
PREPARE stmt_origen FROM @sql_origen;
EXECUTE stmt_origen;
DEALLOCATE PREPARE stmt_origen;

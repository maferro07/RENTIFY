-- Compatible con bases que ya tienen una o ambas columnas de coordenadas.
SET @agregar_latitud = IF(
    EXISTS (SELECT 1 FROM information_schema.columns
            WHERE table_schema = DATABASE() AND table_name = 'inmuebles' AND column_name = 'latitud'),
    'DO 0', 'ALTER TABLE inmuebles ADD COLUMN latitud DECIMAL(10,7) NULL'
);
PREPARE stmt_coordenadas FROM @agregar_latitud;
EXECUTE stmt_coordenadas;
DEALLOCATE PREPARE stmt_coordenadas;

SET @agregar_longitud = IF(
    EXISTS (SELECT 1 FROM information_schema.columns
            WHERE table_schema = DATABASE() AND table_name = 'inmuebles' AND column_name = 'longitud'),
    'DO 0', 'ALTER TABLE inmuebles ADD COLUMN longitud DECIMAL(10,7) NULL'
);
PREPARE stmt_coordenadas FROM @agregar_longitud;
EXECUTE stmt_coordenadas;
DEALLOCATE PREPARE stmt_coordenadas;

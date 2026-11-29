-- Migración 003: Catálogo inicial acotado de características en tipos_interes
-- Se inserta solo si no existe cada tipo, para evitar duplicados en re-ejecuciones.

INSERT INTO `tipos_interes` (`tipo`)
SELECT 'Admite mascotas'
WHERE NOT EXISTS (SELECT 1 FROM `tipos_interes` WHERE `tipo` = 'Admite mascotas');

INSERT INTO `tipos_interes` (`tipo`)
SELECT 'Amueblado'
WHERE NOT EXISTS (SELECT 1 FROM `tipos_interes` WHERE `tipo` = 'Amueblado');

INSERT INTO `tipos_interes` (`tipo`)
SELECT 'Estacionamiento'
WHERE NOT EXISTS (SELECT 1 FROM `tipos_interes` WHERE `tipo` = 'Estacionamiento');

INSERT INTO `tipos_interes` (`tipo`)
SELECT 'Gimnasio'
WHERE NOT EXISTS (SELECT 1 FROM `tipos_interes` WHERE `tipo` = 'Gimnasio');

INSERT INTO `tipos_interes` (`tipo`)
SELECT 'Elevador'
WHERE NOT EXISTS (SELECT 1 FROM `tipos_interes` WHERE `tipo` = 'Elevador');

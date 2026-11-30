-- Migración 005: Unicidad en intereses_usuario por (id_usuario, id_tipo_interes)
-- Soporta "Mis preferencias" del Cliente: una preferencia no puede repetirse para el mismo usuario.
-- 1) Elimina posibles duplicados previos conservando el registro más antiguo.
-- 2) Agrega la restricción única sobre (id_usuario, id_tipo_interes).
-- Ejecutar después de 001-004.

DELETE iu1 FROM `intereses_usuario` iu1
INNER JOIN `intereses_usuario` iu2
    ON iu1.`id_usuario` = iu2.`id_usuario`
   AND iu1.`id_tipo_interes` = iu2.`id_tipo_interes`
   AND iu1.`id_intereses_usuario` > iu2.`id_intereses_usuario`;

ALTER TABLE `intereses_usuario`
    ADD CONSTRAINT `uq_intereses_usuario_usuario_tipo` UNIQUE (`id_usuario`, `id_tipo_interes`);

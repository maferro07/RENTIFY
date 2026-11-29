-- Migración 004: Unicidad en favoritos por (id_usuario, id_publicacion)
-- 1) Comprueba y depura posibles duplicados previos conservando el registro más antiguo.
-- 2) Agrega restricción única sobre (id_usuario, id_publicacion).

DELETE f1 FROM `favoritos` f1
INNER JOIN `favoritos` f2
    ON f1.`id_usuario` = f2.`id_usuario`
   AND f1.`id_publicacion` = f2.`id_publicacion`
   AND f1.`id_favorito` > f2.`id_favorito`;

ALTER TABLE `favoritos`
    ADD CONSTRAINT `uq_favoritos_usuario_publicacion` UNIQUE (`id_usuario`, `id_publicacion`);

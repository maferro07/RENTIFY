-- Ejecutar en el esquema de RENTIFY después de las migraciones 001 a 005.
-- Estatus 1 = Publicada, 0 = Dada de baja. Las bajas anteriores no tienen motivo registrado.
CREATE TABLE IF NOT EXISTS historial_estatus_publicaciones (
    id_historial BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    publicacion_id INT NOT NULL,
    estatus_anterior TINYINT NOT NULL,
    estatus_nuevo TINYINT NOT NULL,
    motivo VARCHAR(40) NULL,
    comentario VARCHAR(300) NULL,
    fecha TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    usuario INT NOT NULL,
    PRIMARY KEY (id_historial),
    KEY idx_historial_publicacion_estatus (publicacion_id, estatus_nuevo, id_historial),
    CONSTRAINT fk_historial_publicacion FOREIGN KEY (publicacion_id) REFERENCES publicaciones (id_publicacion),
    CONSTRAINT fk_historial_usuario FOREIGN KEY (usuario) REFERENCES usuarios (id_usuario),
    CONSTRAINT ck_historial_transicion CHECK (
        (estatus_anterior = 1 AND estatus_nuevo = 0 AND motivo IS NOT NULL)
        OR (estatus_anterior = 0 AND estatus_nuevo = 1 AND motivo IS NULL AND comentario IS NULL)
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

SET NAMES utf8mb4;

CREATE TABLE consultas (
    id INT NOT NULL AUTO_INCREMENT,
    id_publicacion INT NOT NULL,
    nombre VARCHAR(100) NOT NULL,
    correo VARCHAR(254) NOT NULL,
    telefono VARCHAR(16) NULL,
    mensaje VARCHAR(1000) NOT NULL,
    fecha_creacion DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    estatus ENUM('nuevo', 'leído', 'respondido') NOT NULL DEFAULT 'nuevo',
    PRIMARY KEY (id),
    KEY idx_consultas_publicacion_fecha (id_publicacion, fecha_creacion, id),
    CONSTRAINT fk_consultas_publicacion FOREIGN KEY (id_publicacion) REFERENCES publicaciones (id_publicacion)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Una fila por IP o usuario, identificados por un hash. Las ventanas anteriores se reemplazan al recibir otra petición.
CREATE TABLE limites_consultas (
    clave BINARY(32) NOT NULL,
    ventana BIGINT UNSIGNED NOT NULL,
    cantidad SMALLINT UNSIGNED NOT NULL,
    PRIMARY KEY (clave)
) ENGINE=InnoDB;

ALTER TABLE fotos_inmueble
    ADD COLUMN orden INT UNSIGNED NOT NULL DEFAULT 0,
    ADD COLUMN es_principal TINYINT(1) NOT NULL DEFAULT 0,
    ADD COLUMN inmueble_portada INT GENERATED ALWAYS AS (CASE WHEN es_principal = 1 THEN id_inmueble END) STORED,
    ADD CONSTRAINT uq_fotos_inmueble_portada UNIQUE (inmueble_portada),
    ADD CONSTRAINT ck_fotos_inmueble_principal CHECK (es_principal IN (0, 1)),
    ADD KEY idx_fotos_inmueble_galeria (id_inmueble, es_principal DESC, orden, id_foto_inmueble);

-- Mantiene las URLs actuales y conserva como portada la primera foto según el criterio anterior.
UPDATE fotos_inmueble f
INNER JOIN (
    SELECT id_foto_inmueble, ROW_NUMBER() OVER (PARTITION BY id_inmueble ORDER BY id_foto_inmueble) AS posicion
    FROM fotos_inmueble
    WHERE id_inmueble IS NOT NULL
) galeria ON galeria.id_foto_inmueble = f.id_foto_inmueble
SET f.orden = galeria.posicion, f.es_principal = (galeria.posicion = 1);

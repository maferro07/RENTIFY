-- Migración 001: Ampliar ancho de usuarios.contraseña para almacenar hashes de Werkzeug
-- Compatible con filas existentes; ejecutar antes de habilitar contraseñas hasheadas.

ALTER TABLE `usuarios`
    MODIFY COLUMN `contraseña` VARCHAR(255) DEFAULT NULL;

-- =====================================================================
-- Supabase: laboratorio no registrado (ver database/azure-sql/14_otro_laboratorio.sql).
-- Ejecutar ANTES que el script de Azure SQL.
-- =====================================================================
SET search_path TO lab;

ALTER TABLE laboratorio      ADD COLUMN IF NOT EXISTS es_otro boolean NOT NULL DEFAULT false;
ALTER TABLE solicitud_examen ADD COLUMN IF NOT EXISTS laboratorio_otro varchar(200);

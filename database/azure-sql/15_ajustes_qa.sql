/* =====================================================================
   15_ajustes_qa.sql  -  Ajustes de datos tras la auditoría QA del 29-11
   ---------------------------------------------------------------------
   El laboratorio externo de muestra se mostraba al paciente como
   "(ejemplo)". Solo cambia el nombre (se replica solo a Supabase).
   ===================================================================== */
SET NOCOUNT ON;
GO
UPDATE dbo.laboratorio SET nombre = N'Laboratorio Externo Ambato', updated_at = SYSUTCDATETIME()
WHERE nombre = N'Laboratorio Externo Ambato (ejemplo)'
  AND NOT EXISTS (SELECT 1 FROM dbo.laboratorio WHERE nombre = N'Laboratorio Externo Ambato');
GO

/* Regla de hipoglucemia (la base solo tenía la de glucosa alta). Glucosa < 70 mg/dL sugiere E16.2. */
IF NOT EXISTS (SELECT 1 FROM dbo.diagnostico WHERE codigo_cie10 = 'E16.2')
    INSERT INTO dbo.diagnostico (codigo_cie10, nombre, descripcion)
    VALUES ('E16.2', N'Hipoglucemia, no especificada',
            N'Glucosa en ayunas por debajo de 70 mg/dL; descartar ayuno prolongado, fármacos hipoglucemiantes o error de muestra.');
GO
IF NOT EXISTS (SELECT 1 FROM dbo.protocolo p JOIN dbo.diagnostico d ON d.diagnostico_id = p.diagnostico_id WHERE d.codigo_cie10 = 'E16.2')
    INSERT INTO dbo.protocolo (diagnostico_id, indicaciones, duracion_dias)
    SELECT diagnostico_id, N'Repetir glucosa en ayunas; si hay síntomas, dar 15 g de azúcar de absorción rápida y controlar en 15 minutos. Revisar medicación y alimentación.', 7
    FROM dbo.diagnostico WHERE codigo_cie10 = 'E16.2';
GO
DECLARE @dx INT = (SELECT diagnostico_id FROM dbo.diagnostico WHERE codigo_cie10 = 'E16.2');
DECLARE @glu INT = (SELECT pm.parametro_id FROM dbo.parametro_examen pm JOIN dbo.tipo_examen t ON t.tipo_examen_id = pm.tipo_examen_id
                    WHERE t.codigo = 'QS-GLU' AND pm.nombre = N'Glucosa');
DECLARE @cond NVARCHAR(200) = CONCAT(N'[{"parametro_id":', @glu, N',"operador":"<","valor":70}]');
DECLARE @id BIGINT;
IF @dx IS NOT NULL AND @glu IS NOT NULL AND NOT EXISTS (SELECT 1 FROM dbo.regla_diagnostica WHERE codigo = 'R-GLU-HIPO')
    EXEC dbo.sp_guardar_regla @codigo = 'R-GLU-HIPO', @diagnostico_id = @dx, @logica = 'TODAS', @confianza = 'MEDIA',
         @recomendacion = N'Glucosa baja: confirmar con una segunda muestra en ayunas y revisar síntomas, ayuno y medicación.',
         @condiciones = @cond, @fuente = N'ADA Standards of Care - Hipoglucemia', @regla_id = @id OUTPUT;
GO

/* =====================================================================
   14_otro_laboratorio.sql  -  Exámenes en un laboratorio que no está en la lista
   ---------------------------------------------------------------------
   Prueba del 29-11: si el paciente se hizo los exámenes en un laboratorio
   que el administrador no registró, no tenía cómo indicarlo. Ahora elige
   "Otro laboratorio" y escribe el nombre (y la ciudad); queda guardado en
   su solicitud. El laboratorio genérico no aparece en la lista pública.
   También se desactivan los laboratorios que crearon las pruebas
   automáticas ("Laboratorio Prueba ..."), que el paciente veía en su lista.
   Ejecutar después de 13_revision_2011.sql y DESPUÉS de
   08_otro_laboratorio.sql en Supabase.
   ===================================================================== */

SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

IF COL_LENGTH('dbo.laboratorio', 'es_otro') IS NULL
    ALTER TABLE dbo.laboratorio ADD es_otro BIT NOT NULL CONSTRAINT df_laboratorio_es_otro DEFAULT 0;
GO
IF COL_LENGTH('dbo.solicitud_examen', 'laboratorio_otro') IS NULL
    ALTER TABLE dbo.solicitud_examen ADD laboratorio_otro NVARCHAR(200) NULL;
GO
IF NOT EXISTS (SELECT 1 FROM dbo.laboratorio WHERE es_otro = 1)
    INSERT INTO dbo.laboratorio (nombre, direccion, propio, es_otro)
    VALUES (N'Otro laboratorio (no está en la lista)', NULL, 0, 1);
GO
UPDATE dbo.laboratorio SET activo = 0, updated_at = SYSUTCDATETIME()
WHERE propio = 0 AND es_otro = 0 AND activo = 1 AND nombre LIKE N'Laboratorio Prueba %';
GO

/* Igual que en 12_laboratorios.sql, más el nombre del laboratorio no registrado (obligatorio si se elige "Otro"). */
CREATE OR ALTER PROCEDURE dbo.sp_cambiar_laboratorio
    @solicitud_id    BIGINT,
    @laboratorio_id  INT,
    @otro_nombre     NVARCHAR(200) = NULL,
    @usuario_id      BIGINT = NULL
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    DECLARE @estado VARCHAR(20), @tipo VARCHAR(10), @cita_id BIGINT, @propio BIT, @es_otro BIT;
    BEGIN TRY
    BEGIN TRAN;
        SELECT @estado = estado, @tipo = tipo, @cita_id = cita_id
        FROM dbo.solicitud_examen WITH (UPDLOCK, HOLDLOCK) WHERE solicitud_id = @solicitud_id;
        IF @estado IS NULL THROW 50110, 'La solicitud no existe.', 1;
        IF @tipo <> 'EXAMENES' THROW 50111, 'Solo los exámenes se pueden hacer en otro laboratorio.', 1;
        IF @estado <> 'REGISTRADA' THROW 50112, 'Solo se cambia de laboratorio antes de pagar.', 1;
        IF EXISTS (SELECT 1 FROM dbo.pago WHERE solicitud_id = @solicitud_id AND estado IN ('PENDIENTE', 'APROBADO'))
            THROW 50113, 'Hay un pago en curso para esta solicitud.', 1;
        SELECT @propio = propio, @es_otro = es_otro FROM dbo.laboratorio WHERE laboratorio_id = @laboratorio_id AND activo = 1;
        IF @propio IS NULL THROW 50114, 'El laboratorio no existe o está inactivo.', 1;
        IF @es_otro = 1 AND NULLIF(LTRIM(RTRIM(@otro_nombre)), N'') IS NULL
            THROW 50128, 'Escriba el nombre del laboratorio donde se hizo los exámenes.', 1;

        UPDATE dbo.solicitud_examen
        SET laboratorio_id = @laboratorio_id, laboratorio_otro = IIF(@es_otro = 1, LTRIM(RTRIM(@otro_nombre)), NULL),
            updated_at = SYSUTCDATETIME()
        WHERE solicitud_id = @solicitud_id;

        IF @propio = 0 AND @cita_id IS NOT NULL
           AND EXISTS (SELECT 1 FROM dbo.cita WHERE cita_id = @cita_id AND tipo = 'MUESTRA' AND estado = 'PENDIENTE_PAGO')
        BEGIN
            UPDATE dbo.solicitud_examen SET cita_id = NULL WHERE solicitud_id = @solicitud_id;
            EXEC dbo.sp_cancelar_cita @cita_id = @cita_id, @usuario_id = @usuario_id;
        END;

        DECLARE @det NVARCHAR(300) = CONCAT(N'{"laboratorio_id":', @laboratorio_id,
                                             IIF(@es_otro = 1, N',"otro":true', N''), N'}');
        EXEC dbo.sp_auditar @usuario_id = @usuario_id, @accion = 'CAMBIAR_LABORATORIO', @entidad = 'solicitud_examen',
             @entidad_id = @solicitud_id, @detalle = @det;
    COMMIT;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0 ROLLBACK;
        THROW;
    END CATCH;
END;
GO

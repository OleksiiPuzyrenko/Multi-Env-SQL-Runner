-- Multi-script demo, script 1 of 3: where am I?
-- Read-only. Runs fine on every environment.

PRINT CONCAT('Server: ', @@SERVERNAME, ', database: ', DB_NAME());

SELECT
    @@SERVERNAME            AS ServerName,
    DB_NAME()               AS DatabaseName,
    SUSER_SNAME()           AS LoginName,
    SYSDATETIME()           AS ServerTime,
    SERVERPROPERTY('ProductVersion') AS ProductVersion;

GO

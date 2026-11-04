-- Multi-script demo, script 3 of 3: a small report in two batches.
-- Read-only. Shows two batches (split on GO) and several result sets from one script:
-- in Results they appear as "#3 Result 1", "#3 Result 2", ...

PRINT 'Batch 1: databases on this server';

SELECT name AS DatabaseName, state_desc AS State, recovery_model_desc AS RecoveryModel
FROM sys.databases
ORDER BY name;

GO

PRINT 'Batch 2: 1000 rows to see the "Rows in Results" limit';

-- With the default 100 the grid shows "Showing 100 of 1000 rows"; the CSV in the run log has all 1000.
SELECT TOP (1000)
    ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) AS RowNo,
    @@SERVERNAME AS ServerName
FROM sys.all_objects AS a
CROSS JOIN sys.all_objects AS b;

GO

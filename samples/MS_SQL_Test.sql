-- Where am I? Server and database, a message, and 1000 rows.

SELECT 'Server :', @@SERVERNAME, 'Database :', DB_NAME();
PRINT CONCAT('Server: ', @@SERVERNAME, ', database: ', DB_NAME());

-- 1000 rows, to see the "Rows in Results" limit: with the default 100 the grid shows
-- "Showing 100 of 1000 rows"; the CSV in the run log has all 1000.
SELECT TOP (1000)
    ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) AS RowNo,
    @@SERVERNAME AS ServerName
FROM sys.all_objects AS a
CROSS JOIN sys.all_objects AS b;

GO

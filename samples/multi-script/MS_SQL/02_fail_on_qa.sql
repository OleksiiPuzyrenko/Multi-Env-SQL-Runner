-- Multi-script demo, script 2 of 3: fails on purpose on one environment.
-- Read-only. On the environment that matches @FailOn it raises an error, so the app stops
-- and asks: Retry script / Skip script / Skip environment / Abort.
-- Pick "Skip script" to see script 3 still run on that environment.
--
-- Set @FailOn to a part of the server or database name of the environment that should fail
-- (case is ignored). N'' means "never fail". When several environments share one server
-- (LocalDB, for example), match the database instead (for example N'tempdb').
DECLARE @FailOn sysname = N'qa';

DECLARE @Name nvarchar(512) = CONCAT(@@SERVERNAME, N' / ', DB_NAME());

PRINT CONCAT('Checking ', @Name, ' against "', @FailOn, '"');

IF @FailOn <> N'' AND LOWER(@Name) LIKE N'%' + LOWER(@FailOn) + N'%'
    THROW 50001, N'Demo error: this environment is set to fail (see @FailOn at the top of 02_fail_on_qa.sql).', 1;

SELECT @Name AS Environment, N'passed' AS Check02;

GO

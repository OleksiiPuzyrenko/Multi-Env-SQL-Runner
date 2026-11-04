-- mesr: statement-by-statement
-- Multi-script demo, script 3 of 3: a small report, one statement at a time.
-- Read-only. This file has its own mode line, different from scripts 1 and 2: each file's
-- "-- mesr:" line wins over the "PostgreSQL:" switch, which is only the default for files without one.
-- Several result sets from one script appear in Results as "#3 Result 1", "#3 Result 2", ...

select datname as database_name, pg_size_pretty(pg_database_size(datname)) as size
from pg_database
where not datistemplate
order by datname;

-- 1000 rows to see the "Rows in Results" limit: with the default 100 the grid shows
-- "Showing 100 of 1000 rows"; the CSV in the run log has all 1000.
select n as row_no, current_database() as database_name
from generate_series(1, 1000) as n;

-- mesr: whole-script
--
-- The line above sets how the app runs this script on PostgreSQL. It must stay within the first 5 lines.
--   whole-script            the script goes as one request and runs as one transaction:
--                           on an error nothing is applied, so Retry is safe (the default).
--   statement-by-statement  the app splits the script on ";" and runs each statement on its own
--                           with autocommit; needed for CREATE INDEX CONCURRENTLY, VACUUM and the like.
-- To switch, change the word after "mesr:".
--
-- The same choice is in the UI: the "PostgreSQL:" switch next to the run buttons (PostgreSQL tab only).
-- Which one wins:
--   * The run always uses the switch.
--   * This line wins over the switch: whenever the script text changes or you open the PostgreSQL tab,
--     the switch is set from this line and shows "(from script)". A choice made by hand on the switch
--     holds only until the next edit of the script.
--   * Without this line, the switch alone decides (default: Whole script).
-- So to pick the mode by hand, delete this line.

-- Where am I? The server address and database, and a message.
do $$
begin
    raise notice 'Server: %, database: %',
        coalesce(host(inet_server_addr()) || ':' || inet_server_port(), 'local socket'), current_database();
end
$$;

select 'Server :', coalesce(host(inet_server_addr()) || ':' || inet_server_port(), 'local socket'),
       'Database :', current_database();

-- 1000 rows, to see the "Rows in Results" limit: with the default 100 the grid shows
-- "Showing 100 of 1000 rows"; the CSV in the run log has all 1000.
select n as row_no, current_database() as database_name
from generate_series(1, 1000) as n;

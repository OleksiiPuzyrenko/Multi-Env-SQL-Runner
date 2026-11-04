-- mesr: whole-script
-- Multi-script demo, script 2 of 3: fails on purpose on one environment.
-- Read-only. On the environment whose database name contains fail_on it raises an error,
-- so the app stops and asks: Retry script / Skip script / Skip environment / Abort.
-- Pick "Skip script" to see script 3 still run on that environment.
--
-- Set fail_on below to a part of the database name of the environment that should fail
-- (case is ignored); '' means "never fail".

do $$
declare
    fail_on text := 'qa';
begin
    raise notice 'Checking % against "%"', current_database(), fail_on;

    if fail_on <> '' and position(lower(fail_on) in lower(current_database())) > 0 then
        raise exception 'Demo error: this environment is set to fail (see fail_on in 02_fail_on_qa.sql).';
    end if;
end
$$;

select current_database() as environment, 'passed' as check_02;

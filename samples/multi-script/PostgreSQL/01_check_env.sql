-- mesr: whole-script
-- Multi-script demo, script 1 of 3: where am I?
-- Read-only. Runs fine on every environment.

do $$
begin
    raise notice 'Server: %, database: %',
        coalesce(host(inet_server_addr()) || ':' || inet_server_port(), 'local socket'), current_database();
end
$$;

select coalesce(host(inet_server_addr()) || ':' || inet_server_port(), 'local socket') as server_name,
       current_database()                as database_name,
       current_user                      as login_name,
       now()                             as server_time,
       current_setting('server_version') as server_version;

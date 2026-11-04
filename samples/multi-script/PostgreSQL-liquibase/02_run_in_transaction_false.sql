--liquibase formatted sql
--changeset demo.user:mesr-demo-02 labels:DEMO-1 context:all runAlways:true runInTransaction:false
-- Liquibase demo, file 2 of 4: runInTransaction:false, as CREATE INDEX CONCURRENTLY and VACUUM need.
-- Liquibase runs each statement on its own, without a transaction, so the app picks
-- "statement (liquibase)": statement by statement, each with autocommit.
-- Safe on any environment: only a temporary table, gone when the connection closes.

create temp table mesr_demo (id int, name text);
insert into mesr_demo select n, 'row ' || n from generate_series(1, 100) as n;
create index concurrently mesr_demo_name on mesr_demo (name);
vacuum analyze mesr_demo;
select count(*) as rows_in_demo from mesr_demo;

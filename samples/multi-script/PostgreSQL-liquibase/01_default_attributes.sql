--liquibase formatted sql
--changeset demo.user:mesr-demo-01 labels:DEMO-1 context:all runAlways:true
-- Liquibase demo, file 1 of 4: default attributes (splitStatements:true, runInTransaction:true).
-- Liquibase splits on ";" but runs the whole changeset in one transaction, so the app picks
-- "whole (liquibase)": one request, one transaction. The Mode column and the note next to the
-- "PostgreSQL:" switch say where the mode came from.
-- Safe on any environment: only a temporary table, gone when the connection closes.

create temp table mesr_demo (id int primary key, name text);
insert into mesr_demo values (1, 'one'), (2, 'two');
update mesr_demo set name = 'TWO' where id = 2;
select * from mesr_demo order by id;

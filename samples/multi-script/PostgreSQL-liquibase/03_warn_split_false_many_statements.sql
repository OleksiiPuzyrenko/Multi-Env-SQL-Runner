--liquibase formatted sql
--changeset demo.user:mesr-demo-03 labels:DEMO-1 context:all runAlways:true splitStatements:false
-- Liquibase demo, file 3 of 4: a WARNING case. splitStatements:false is meant for ONE statement with
-- inner semicolons (DO $$ ... $$, CREATE FUNCTION ... $$ ... $$). Here it wraps several standalone
-- statements, which Liquibase/JDBC may send as one statement. The Mode column shows
-- "⚠ whole (liquibase)" and Run asks "Liquibase warnings ... Run anyway?" (default No).
-- Fix: remove splitStatements:false. The app itself runs this file fine (whole script).
-- Safe on any environment: only a temporary table, gone when the connection closes.

create temp table mesr_demo (id int, name text);
insert into mesr_demo values (1, 'one');
insert into mesr_demo values (2, 'two');
select * from mesr_demo order by id;

--liquibase formatted sql
--changeset demo.user:mesr-demo-04 labels:DEMO-1 context:all runAlways:true
-- Liquibase demo, file 4 of 4: a WARNING case. CREATE INDEX CONCURRENTLY cannot run inside a
-- transaction, but this changeset keeps the default runInTransaction:true, so Liquibase would fail.
-- The Mode column shows "⚠ whole (liquibase)" and Run asks "Liquibase warnings ... Run anyway?".
-- Answer Yes to see the same failure here: "CREATE INDEX CONCURRENTLY cannot run inside a
-- transaction block". Fix: add runInTransaction:false (like file 2).
-- Safe on any environment: only a temporary table, gone when the connection closes.

create temp table mesr_demo (id int, name text);
create index concurrently mesr_demo_name on mesr_demo (name);

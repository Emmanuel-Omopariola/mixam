begin;

do $$
declare
    target record;
begin
    for target in
        select schemaname, tablename
        from pg_tables
        where schemaname = 'public'
    loop
        execute format(
            'alter table %I.%I enable row level security',
            target.schemaname,
            target.tablename
        );
        execute format(
            'revoke all privileges on table %I.%I from public, anon, authenticated',
            target.schemaname,
            target.tablename
        );
        execute format(
            'grant all privileges on table %I.%I to service_role',
            target.schemaname,
            target.tablename
        );
    end loop;
end;
$$;

alter default privileges in schema public
    revoke all privileges on tables from public, anon, authenticated;

alter default privileges in schema public
    grant all privileges on tables to service_role;

do $$
declare
    target record;
begin
    for target in
        select sequence_schema, sequence_name
        from information_schema.sequences
        where sequence_schema = 'public'
    loop
        execute format(
            'revoke all privileges on sequence %I.%I from public, anon, authenticated',
            target.sequence_schema,
            target.sequence_name
        );
        execute format(
            'grant all privileges on sequence %I.%I to service_role',
            target.sequence_schema,
            target.sequence_name
        );
    end loop;
end;
$$;

alter table storage.objects enable row level security;
revoke all privileges on table storage.objects from public, anon, authenticated;
grant all privileges on table storage.objects to service_role;

update storage.buckets
set public = false
where id in ('voice-references', 'generated-audio')
  and public is distinct from false;

commit;

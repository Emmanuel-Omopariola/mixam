alter table public.workspace_accounts
    add column if not exists disabled_at timestamptz,
    add column if not exists last_active_at timestamptz;

update public.workspace_accounts as account
set last_active_at = coalesce(
    (
        select max(session.created_at)
        from public.workspace_sessions as session
        where session.workspace_id = account.workspace_id
    ),
    account.updated_at
)
where account.last_active_at is null
  and account.deleted_at is null;

create or replace function public.mixam_record_owner_access_failure(
    p_identifier_hash text
)
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
    insert into public.workspace_access_attempts (
        identifier_hash, failed_attempts, window_started_at, blocked_until, updated_at
    )
    values (p_identifier_hash, 1, now(), null, now())
    on conflict (identifier_hash) do update
    set failed_attempts = case
            when workspace_access_attempts.window_started_at < now() - interval '15 minutes'
                then 1
            else workspace_access_attempts.failed_attempts + 1
        end,
        window_started_at = case
            when workspace_access_attempts.window_started_at < now() - interval '15 minutes'
                then now()
            else workspace_access_attempts.window_started_at
        end,
        blocked_until = case
            when workspace_access_attempts.window_started_at < now() - interval '15 minutes'
                then null
            when workspace_access_attempts.failed_attempts + 1 >= 10
                then now() + interval '15 minutes'
            else null
        end,
        updated_at = now();
end;
$$;

revoke all on function public.mixam_record_owner_access_failure(text)
    from public, anon, authenticated;
grant execute on function public.mixam_record_owner_access_failure(text)
    to service_role;

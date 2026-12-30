create table if not exists public.workspace_accounts (
    workspace_id uuid primary key references public.workspaces(id) on delete cascade,
    display_name text,
    code_salt text,
    code_hash text,
    kaggle_username text,
    hash_algorithm text not null default 'argon2id'
        check (hash_algorithm in ('argon2id', 'pbkdf2_sha256')),
    setup_required boolean not null default false,
    is_owner boolean not null default false,
    deleted_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check (
        deleted_at is not null
        or (code_hash is not null and (hash_algorithm = 'argon2id' or code_salt is not null))
    ),
    check (deleted_at is not null or setup_required or display_name is not null)
);

create unique index if not exists workspace_accounts_display_name_lower_idx
    on public.workspace_accounts (lower(display_name))
    where display_name is not null and deleted_at is null;

create unique index if not exists workspace_accounts_single_owner_idx
    on public.workspace_accounts (is_owner)
    where is_owner and deleted_at is null;

insert into public.workspace_accounts (
    workspace_id,
    code_salt,
    code_hash,
    hash_algorithm,
    setup_required,
    is_owner
)
select access_code.workspace_id, access_code.salt, access_code.code_hash,
       'pbkdf2_sha256', true, true
from public.workspace_access_codes as access_code
where access_code.label = 'initial'
  and access_code.enabled
  and access_code.revoked_at is null
order by access_code.created_at asc
limit 1
on conflict (workspace_id) do nothing;

create table if not exists public.workspace_kaggle_credentials (
    workspace_id uuid primary key references public.workspaces(id) on delete cascade,
    encrypted_token text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

alter table public.generation_jobs
    add column if not exists kaggle_username text;

alter table public.mixam_kaggle_execution_leases
    drop constraint if exists mixam_kaggle_execution_leases_lease_key_check;

alter table public.mixam_kaggle_execution_leases
    add column if not exists workspace_id uuid
        references public.workspaces(id) on delete cascade;

update public.mixam_kaggle_execution_leases as lease
set workspace_id = coalesce(
    (
        select job.workspace_id
        from public.generation_jobs as job
        where job.id = lease.job_id
    ),
    (
        select account.workspace_id
        from public.workspace_accounts as account
        where account.is_owner
        order by account.created_at asc
        limit 1
    )
)
where lease.workspace_id is null;

update public.mixam_kaggle_execution_leases
set lease_key = workspace_id::text
where workspace_id is not null;

alter table public.mixam_kaggle_execution_leases
    alter column workspace_id set not null;

create unique index if not exists mixam_kaggle_execution_leases_workspace_idx
    on public.mixam_kaggle_execution_leases (workspace_id);

insert into public.mixam_kaggle_execution_leases (lease_key, workspace_id)
select workspace.id::text, workspace.id
from public.workspaces as workspace
on conflict (lease_key) do nothing;

create or replace function public.mixam_claim_kaggle_execution(
    p_workspace_id uuid,
    p_job_id text
)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
begin
    if not exists (
        select 1
        from public.generation_jobs
        where id = p_job_id
          and workspace_id = p_workspace_id
    ) then
        return false;
    end if;

    insert into public.mixam_kaggle_execution_leases (lease_key, workspace_id)
    values (p_workspace_id::text, p_workspace_id)
    on conflict (lease_key) do nothing;

    update public.mixam_kaggle_execution_leases
    set job_id = p_job_id,
        acquired_at = now(),
        updated_at = now()
    where workspace_id = p_workspace_id
      and (job_id is null or job_id = p_job_id);
    return found;
end;
$$;

create or replace function public.mixam_release_kaggle_execution(
    p_workspace_id uuid,
    p_job_id text
)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
begin
    update public.mixam_kaggle_execution_leases
    set job_id = null,
        acquired_at = null,
        updated_at = now()
    where workspace_id = p_workspace_id
      and job_id = p_job_id;
    return found;
end;
$$;

create or replace function public.mixam_claim_kaggle_execution(p_job_id text)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
declare
    job_workspace_id uuid;
begin
    select workspace_id into job_workspace_id
    from public.generation_jobs
    where id = p_job_id;
    if job_workspace_id is null then
        return false;
    end if;
    return public.mixam_claim_kaggle_execution(job_workspace_id, p_job_id);
end;
$$;

create or replace function public.mixam_release_kaggle_execution(p_job_id text)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
declare
    job_workspace_id uuid;
begin
    select workspace_id into job_workspace_id
    from public.generation_jobs
    where id = p_job_id;
    if job_workspace_id is null then
        return false;
    end if;
    return public.mixam_release_kaggle_execution(job_workspace_id, p_job_id);
end;
$$;

create or replace function public.mixam_fail_kaggle_job(
    p_job_id text,
    p_workspace_id uuid,
    p_error text
)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
begin
    update public.generation_jobs
    set status = 'failed',
        phase = 'Generation failed.',
        error_message = p_error,
        updated_at = now()
    where id = p_job_id
      and workspace_id = p_workspace_id
      and status in ('queued', 'preparing', 'running', 'retrieving');
    if not found then
        return false;
    end if;

    perform public.mixam_release_kaggle_execution(p_workspace_id, p_job_id);
    return true;
end;
$$;

alter table public.workspace_accounts enable row level security;
alter table public.workspace_kaggle_credentials enable row level security;
grant select, insert, update, delete on
    public.workspace_accounts,
    public.workspace_kaggle_credentials
to service_role;
grant select, insert, update, delete
on public.mixam_kaggle_execution_leases to service_role;
grant update on public.generation_jobs to service_role;

revoke all on function public.mixam_claim_kaggle_execution(uuid, text)
    from public, anon, authenticated;
revoke all on function public.mixam_release_kaggle_execution(uuid, text)
    from public, anon, authenticated;
revoke all on function public.mixam_claim_kaggle_execution(text)
    from public, anon, authenticated;
revoke all on function public.mixam_release_kaggle_execution(text)
    from public, anon, authenticated;
revoke all on function public.mixam_fail_kaggle_job(text, uuid, text)
    from public, anon, authenticated;

grant execute on function public.mixam_claim_kaggle_execution(uuid, text)
    to service_role;
grant execute on function public.mixam_release_kaggle_execution(uuid, text)
    to service_role;
grant execute on function public.mixam_claim_kaggle_execution(text)
    to service_role;
grant execute on function public.mixam_release_kaggle_execution(text)
    to service_role;
grant execute on function public.mixam_fail_kaggle_job(text, uuid, text)
    to service_role;

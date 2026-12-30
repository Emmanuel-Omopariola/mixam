alter table public.generation_jobs
    add column if not exists kaggle_kernel_ref text,
    add column if not exists kaggle_version integer,
    add column if not exists kaggle_dataset_id text,
    add column if not exists kaggle_submission_state text,
    add column if not exists kaggle_submitted_at timestamptz;

create table if not exists public.mixam_kaggle_execution_leases (
    lease_key text primary key check (lease_key = 'shared-kaggle-kernel'),
    job_id text,
    acquired_at timestamptz,
    updated_at timestamptz not null default now(),
    check ((job_id is null) = (acquired_at is null))
);

insert into public.mixam_kaggle_execution_leases (lease_key)
values ('shared-kaggle-kernel')
on conflict (lease_key) do nothing;

alter table public.mixam_kaggle_execution_leases enable row level security;
grant select, insert, update on public.mixam_kaggle_execution_leases to service_role;

create or replace function public.mixam_claim_kaggle_execution(p_job_id text)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
begin
    update public.mixam_kaggle_execution_leases
    set job_id = p_job_id,
        acquired_at = now(),
        updated_at = now()
    where lease_key = 'shared-kaggle-kernel'
      and job_id is null;
    return found;
end;
$$;

create or replace function public.mixam_release_kaggle_execution(p_job_id text)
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
    where lease_key = 'shared-kaggle-kernel'
      and job_id = p_job_id;
    return found;
end;
$$;

revoke all on function public.mixam_claim_kaggle_execution(text)
    from public, anon, authenticated;
revoke all on function public.mixam_release_kaggle_execution(text)
    from public, anon, authenticated;
grant execute on function public.mixam_claim_kaggle_execution(text) to service_role;
grant execute on function public.mixam_release_kaggle_execution(text) to service_role;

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

    update public.mixam_kaggle_execution_leases
    set job_id = null,
        acquired_at = null,
        updated_at = now()
    where lease_key = 'shared-kaggle-kernel'
      and job_id = p_job_id;
    return true;
end;
$$;

revoke all on function public.mixam_fail_kaggle_job(text, uuid, text)
    from public, anon, authenticated;
grant execute on function public.mixam_fail_kaggle_job(text, uuid, text)
    to service_role;

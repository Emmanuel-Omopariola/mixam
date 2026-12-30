create table if not exists public.workspaces (
    id uuid primary key default gen_random_uuid(),
    slug text not null unique,
    name text not null check (char_length(name) between 1 and 100),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

insert into public.workspaces (id, slug, name)
select legacy.owner_id, 'legacy-' || legacy.owner_id::text, 'Existing workspace'
from (
    select owner_id from public.projects where owner_id is not null
    union
    select owner_id from public.voice_samples where owner_id is not null
    union
    select owner_id from public.narration_scripts where owner_id is not null
    union
    select owner_id from public.generation_jobs where owner_id is not null
    union
    select owner_id from public.generated_audio where owner_id is not null
) as legacy
on conflict (id) do nothing;

alter table public.projects alter column owner_id drop not null;
alter table public.projects
    add column if not exists workspace_id uuid references public.workspaces(id) on delete cascade;
update public.projects set workspace_id = owner_id where workspace_id is null and owner_id is not null;

alter table public.voice_samples alter column owner_id drop not null;
alter table public.voice_samples
    add column if not exists workspace_id uuid references public.workspaces(id) on delete cascade;
update public.voice_samples set workspace_id = owner_id where workspace_id is null and owner_id is not null;
alter table public.voice_samples
    add column if not exists name text not null default 'Voice sample'
        check (char_length(name) between 1 and 100);
alter table public.voice_samples
    add column if not exists metadata jsonb not null default '{}'::jsonb;

alter table public.narration_scripts alter column owner_id drop not null;
alter table public.narration_scripts
    add column if not exists workspace_id uuid references public.workspaces(id) on delete cascade;
update public.narration_scripts set workspace_id = owner_id where workspace_id is null and owner_id is not null;

alter table public.generation_jobs alter column owner_id drop not null;
alter table public.generation_jobs
    add column if not exists workspace_id uuid references public.workspaces(id) on delete cascade;
update public.generation_jobs set workspace_id = owner_id where workspace_id is null and owner_id is not null;
alter table public.generation_jobs alter column voice_sample_id drop not null;

alter table public.generated_audio alter column owner_id drop not null;
alter table public.generated_audio
    add column if not exists workspace_id uuid references public.workspaces(id) on delete cascade;
update public.generated_audio set workspace_id = owner_id where workspace_id is null and owner_id is not null;

do $$
begin
    if not exists (select 1 from pg_constraint where conname = 'projects_owner_or_workspace_check') then
        alter table public.projects add constraint projects_owner_or_workspace_check
            check (owner_id is not null or workspace_id is not null) not valid;
    end if;
    if not exists (select 1 from pg_constraint where conname = 'voice_samples_owner_or_workspace_check') then
        alter table public.voice_samples add constraint voice_samples_owner_or_workspace_check
            check (owner_id is not null or workspace_id is not null) not valid;
    end if;
    if not exists (select 1 from pg_constraint where conname = 'narration_scripts_owner_or_workspace_check') then
        alter table public.narration_scripts add constraint narration_scripts_owner_or_workspace_check
            check (owner_id is not null or workspace_id is not null) not valid;
    end if;
    if not exists (select 1 from pg_constraint where conname = 'generation_jobs_owner_or_workspace_check') then
        alter table public.generation_jobs add constraint generation_jobs_owner_or_workspace_check
            check (owner_id is not null or workspace_id is not null) not valid;
    end if;
    if not exists (select 1 from pg_constraint where conname = 'generated_audio_owner_or_workspace_check') then
        alter table public.generated_audio add constraint generated_audio_owner_or_workspace_check
            check (owner_id is not null or workspace_id is not null) not valid;
    end if;
end;
$$;

create table if not exists public.voice_profiles (
    id uuid primary key default gen_random_uuid(),
    workspace_id uuid not null references public.workspaces(id) on delete cascade,
    name text not null check (char_length(name) between 1 and 100),
    storage_path text not null unique,
    transcript text not null check (char_length(transcript) between 1 and 2000),
    duration_seconds numeric not null check (duration_seconds between 2 and 30),
    sample_rate integer not null check (sample_rate between 8000 and 96000),
    channels smallint not null check (channels between 1 and 2),
    file_size_bytes bigint not null check (file_size_bytes > 0),
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

alter table public.generation_jobs
    add column if not exists voice_profile_id uuid
        references public.voice_profiles(id) on delete set null;

create table if not exists public.workspace_access_codes (
    id uuid primary key default gen_random_uuid(),
    workspace_id uuid not null references public.workspaces(id) on delete cascade,
    label text not null check (char_length(label) between 1 and 100),
    salt text not null,
    code_hash text not null,
    enabled boolean not null default true,
    created_at timestamptz not null default now(),
    revoked_at timestamptz,
    unique (workspace_id, label)
);

create table if not exists public.workspace_sessions (
    token_hash text primary key,
    workspace_id uuid not null references public.workspaces(id) on delete cascade,
    created_at timestamptz not null default now(),
    expires_at timestamptz not null,
    revoked_at timestamptz
);

create table if not exists public.workspace_access_attempts (
    identifier_hash text primary key,
    failed_attempts integer not null default 0 check (failed_attempts >= 0),
    window_started_at timestamptz not null default now(),
    blocked_until timestamptz,
    updated_at timestamptz not null default now()
);

create index if not exists projects_workspace_created_idx
    on public.projects(workspace_id, created_at);
create index if not exists voice_samples_workspace_created_idx
    on public.voice_samples(workspace_id, created_at desc);
create index if not exists narration_scripts_workspace_created_idx
    on public.narration_scripts(workspace_id, created_at desc);
create index if not exists generation_jobs_workspace_created_idx
    on public.generation_jobs(workspace_id, created_at desc);
create index if not exists generated_audio_workspace_created_idx
    on public.generated_audio(workspace_id, created_at desc);
create index if not exists voice_profiles_workspace_created_idx
    on public.voice_profiles(workspace_id, created_at desc);
create index if not exists workspace_sessions_workspace_expiry_idx
    on public.workspace_sessions(workspace_id, expires_at)
    where revoked_at is null;

alter table public.workspaces enable row level security;
alter table public.voice_profiles enable row level security;
alter table public.workspace_access_codes enable row level security;
alter table public.workspace_sessions enable row level security;
alter table public.workspace_access_attempts enable row level security;

create or replace function public.mixam_record_access_failure(p_identifier_hash text)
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
            when workspace_access_attempts.failed_attempts + 1 >= 5
                then now() + interval '15 minutes'
            else null
        end,
        updated_at = now();
end;
$$;

revoke all on function public.mixam_record_access_failure(text) from public, anon, authenticated;
grant execute on function public.mixam_record_access_failure(text) to service_role;

drop policy if exists "Users manage their own workspaces" on public.workspaces;
create policy "Users manage their own workspaces"
    on public.workspaces for select to authenticated
    using (id = auth.uid());

drop policy if exists "Users manage their own voice profiles" on public.voice_profiles;
create policy "Users manage their own voice profiles"
    on public.voice_profiles for all to authenticated
    using (workspace_id = auth.uid())
    with check (workspace_id = auth.uid());

grant select, insert, update, delete on
    public.workspaces,
    public.projects,
    public.voice_samples,
    public.voice_profiles,
    public.narration_scripts,
    public.generation_jobs,
    public.generated_audio,
    public.workspace_access_codes,
    public.workspace_sessions,
    public.workspace_access_attempts
to service_role;

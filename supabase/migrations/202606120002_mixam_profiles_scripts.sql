create table if not exists public.user_profiles (
    id uuid primary key references auth.users(id) on delete cascade,
    display_name text,
    avatar_url text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table if not exists public.narration_scripts (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null references auth.users(id) on delete cascade,
    project_id uuid not null references public.projects(id) on delete cascade,
    title text not null default 'Untitled narration'
        check (char_length(title) between 1 and 100),
    content text not null check (char_length(content) between 1 and 400),
    language text not null default 'English',
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

alter table public.generation_jobs
    add column if not exists script_id uuid references public.narration_scripts(id);

alter table public.generation_jobs
    add column if not exists reference_audio_duration_seconds numeric
        check (
            reference_audio_duration_seconds is null
            or reference_audio_duration_seconds between 2 and 30
        );

alter table public.voice_samples
    add column if not exists updated_at timestamptz not null default now();

alter table public.generation_jobs
    add column if not exists output_format text not null default 'wav'
        check (output_format in ('wav', 'mp3'));

alter table public.generated_audio
    add column if not exists updated_at timestamptz not null default now();

create index if not exists narration_scripts_owner_created_idx
    on public.narration_scripts(owner_id, created_at desc);
create index if not exists narration_scripts_project_created_idx
    on public.narration_scripts(project_id, created_at desc);
create index if not exists generation_jobs_project_created_idx
    on public.generation_jobs(project_id, created_at desc);
create index if not exists generation_jobs_status_created_idx
    on public.generation_jobs(status, created_at desc);
create index if not exists generated_audio_project_created_idx
    on public.generated_audio(project_id, created_at desc);

alter table public.user_profiles enable row level security;
alter table public.narration_scripts enable row level security;

drop policy if exists "Users manage their own profile" on public.user_profiles;
create policy "Users manage their own profile"
    on public.user_profiles for all to authenticated
    using (id = auth.uid())
    with check (id = auth.uid());

drop policy if exists "Users manage their own narration scripts" on public.narration_scripts;
create policy "Users manage their own narration scripts"
    on public.narration_scripts for all to authenticated
    using (owner_id = auth.uid())
    with check (owner_id = auth.uid());

create or replace function public.handle_new_user_profile()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
    insert into public.user_profiles (id)
    values (new.id)
    on conflict (id) do nothing;
    return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
    after insert on auth.users
    for each row execute function public.handle_new_user_profile();

create or replace function public.set_mixam_updated_at()
returns trigger
language plpgsql
as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

drop trigger if exists set_projects_updated_at on public.projects;
create trigger set_projects_updated_at
    before update on public.projects
    for each row execute function public.set_mixam_updated_at();

drop trigger if exists set_user_profiles_updated_at on public.user_profiles;
create trigger set_user_profiles_updated_at
    before update on public.user_profiles
    for each row execute function public.set_mixam_updated_at();

drop trigger if exists set_voice_samples_updated_at on public.voice_samples;
create trigger set_voice_samples_updated_at
    before update on public.voice_samples
    for each row execute function public.set_mixam_updated_at();

drop trigger if exists set_narration_scripts_updated_at on public.narration_scripts;
create trigger set_narration_scripts_updated_at
    before update on public.narration_scripts
    for each row execute function public.set_mixam_updated_at();

drop trigger if exists set_generation_jobs_updated_at on public.generation_jobs;
create trigger set_generation_jobs_updated_at
    before update on public.generation_jobs
    for each row execute function public.set_mixam_updated_at();

drop trigger if exists set_generated_audio_updated_at on public.generated_audio;
create trigger set_generated_audio_updated_at
    before update on public.generated_audio
    for each row execute function public.set_mixam_updated_at();

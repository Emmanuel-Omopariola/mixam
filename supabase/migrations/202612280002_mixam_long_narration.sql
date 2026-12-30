alter table public.generation_jobs
    drop constraint if exists generation_jobs_script_check;

alter table public.generation_jobs
    add constraint generation_jobs_script_length_check
        check (char_length(script) between 1 and 12000);

alter table public.narration_scripts
    drop constraint if exists narration_scripts_content_check;

alter table public.narration_scripts
    add constraint narration_scripts_content_length_check
        check (char_length(content) between 1 and 12000);

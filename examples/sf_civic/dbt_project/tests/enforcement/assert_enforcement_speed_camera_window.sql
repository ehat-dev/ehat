-- The fact holds exactly the published rows. The loader decides whether a window may be empty (allow_empty in
-- sources_manifest.yml): before the program (2025-04-01) and after the last release there is nothing to load.
-- Citations began on 2025-08-05.
with totals as (
    select
        count(*) as camera_days,
        count(case when enforcement_date < {{ to_dt("'2025-04-01'") }} then 1 end) as before_program,
        count(case when enforcement_date > {{ sf_civic_backlog_window_end() }} then 1 end) as after_window,
        count(case when citations_issued > 0 and enforcement_date < {{ to_dt("'2025-08-05'") }} then 1 end) as early_citations
    from {{ ref('fct_speed_camera_daily') }}
),
published as (
    select count(*) as raw_rows
    from {{ source('sf_civic_raw', 'raw_speed_camera_citations') }}
)
select t.camera_days, p.raw_rows, t.before_program, t.after_window, t.early_citations
from totals t
cross join published p
where t.camera_days <> p.raw_rows
   or t.before_program > 0
   or t.after_window > 0
   or t.early_citations > 0

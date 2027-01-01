-- The date behind each fiscal_day entity reaches one calendar day and the July 1 fiscal year. Dates outside the time spine
-- (early ballots and rolls) have no fiscal year; dates inside it always do. No date may fall after the as-of cutoff.
{%- set activity_dates = [
    ('fct_sov_district_results', 'election_date'),
    ('fct_building_inspections', 'appointment_date'), ('fct_permit_inspection_funnel', 'filed_date'),
    ('fct_dbi_complaints', 'date_filed'), ('fct_dbi_violations', 'complaint_filed_date'),
    ('fct_dbi_complaint_backlog_daily', 'snapshot_date'), ('fct_parking_citations', 'issued_date'),
    ('fct_speed_camera_daily', 'enforcement_date'), ('fct_health_inspections', 'inspection_date'),
    ('fct_street_use_permits', 'permit_start_date'), ('fct_street_use_permit_active_daily', 'date_day'),
    ('dim_ballot_propositions', 'election_date'),
    ('fct_sfo_passengers', 'activity_month'), ('fct_sfo_landings', 'activity_month'),
    ('fct_property_tax_rolls', 'roll_start_date'), ('fct_property_exemptions', 'roll_start_date'),
    ('fct_parcel_roll_years', 'roll_start_date'), ('fct_development_pipeline', 'snapshot_date'),
    ('fct_affordable_housing_pipeline', 'snapshot_date'), ('fct_affordable_income_tiers', 'snapshot_date'),
] %}
{%- set spine_start = to_dt("'" ~ var('sf_civic_spine_start') ~ "'") %}
{%- set spine_end = to_dt("'" ~ var('sf_civic_spine_end') ~ "'") %}

with checked as (
    {%- for model, day in activity_dates %}
    select
        '{{ model }}' as table_name,
        (select count(*) from {{ ref(model) }}) as expected_rows,
        count(*) as joined_rows,
        count(case when f.{{ day }} is null then 1 end) as undated_rows,
        count(case when s.fiscal_year is null and f.{{ day }} between {{ spine_start }} and {{ spine_end }} then 1 end) as unmatched_rows,
        count(case when s.fiscal_year <> extract(year from f.{{ day }}) + case when extract(month from f.{{ day }}) >= 7 then 1 else 0 end then 1 end) as wrong_year_rows,
        count(case when f.{{ day }} > {{ sf_civic_as_of_cutoff() }} then 1 end) as after_as_of_rows
    from {{ ref(model) }} f
    left join {{ ref('dim_time_spine') }} s
        on s.date_day = f.{{ day }}
    {%- if not loop.last %}
    union all
    {%- endif %}
    {%- endfor %}
)

select *
from checked
where joined_rows <> expected_rows
   or undated_rows + unmatched_rows + wrong_year_rows + after_as_of_rows > 0

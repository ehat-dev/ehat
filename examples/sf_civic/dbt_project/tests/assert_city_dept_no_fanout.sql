-- Every operational row reaches exactly one finance department: the join neither drops, repeats nor leaves rows unmatched.
{%- set operational_models = [
    'fct_sfpd_incidents', 'fct_fire_ems_calls', 'fct_parking_transactions', 'dim_parking_meters', 'dim_muni_stops', 'dim_muni_routes',
    'fct_building_permits', 'fct_311_cases', 'fct_311_open_backlog',
    'dim_speed_camera_sites', 'fct_speed_camera_daily', 'fct_parking_citations', 'fct_building_inspections', 'fct_dbi_complaints',
    'fct_dbi_violations', 'fct_permit_inspection_funnel', 'fct_dbi_complaint_backlog_daily', 'fct_health_inspections',
    'fct_street_use_permits', 'fct_street_use_permit_active_daily', 'dim_ballot_propositions', 'dim_election_precincts', 'fct_sov_district_results',
    'fct_sfo_passengers', 'fct_sfo_landings', 'fct_street_trees',
    'fct_property_tax_rolls', 'fct_property_exemptions', 'fct_parcel_roll_years',
    'fct_development_pipeline', 'fct_affordable_housing_pipeline', 'fct_affordable_income_tiers',
] %}
{%- set codes = ['POL', 'FIR', 'MTA', 'DBI', 'DPH', 'DPW', 'AIR', 'ASR', 'CPC', 'MYR', 'REG'] %}

with checked as (
    {%- for model in operational_models %}
    select
        '{{ model }}' as table_name,
        (select count(*) from {{ ref(model) }}) as expected_rows,
        count(*) as joined_rows,
        count(d.department_name) as named_rows
    from {{ ref(model) }} f
    left join {{ ref('dim_city_department') }} d
        on d.department_code = f.department_code
    union all
    {%- endfor %}
    -- Some operational tables are empty in some presets, so the codes are also checked on the dimension itself.
    select
        'dim_city_department' as table_name,
        {{ codes | length }} as expected_rows,
        count(*) as joined_rows,
        count(distinct case when d.department_name is not null then d.department_code end) as named_rows
    from {{ ref('dim_city_department') }} d
    where d.department_code in ('{{ codes | join("', '") }}')
)

select *
from checked
where joined_rows <> expected_rows
   or named_rows <> expected_rows

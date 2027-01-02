-- Recompute every mart cell from the core facts. A count without rows is 0 in the mart, so zeros are left out on both
-- sides. Camera cells are compared as they are: 0 where cameras reported none, null where no camera reported.
{% set measures = [
    ('parking_citations_sampled', 'fct_parking_citations', 'issued_date', 'count(*)'),
    ('parking_fines_usd_sampled', 'fct_parking_citations', 'issued_date', 'sum(f.fine_amount_usd)'),
    ('dbi_inspections', 'fct_building_inspections', 'appointment_date', 'count(case when f.is_site_visit = 1 then 1 end)'),
    ('dbi_inspections_failed', 'fct_building_inspections', 'appointment_date', "count(case when f.is_site_visit = 1 and f.result = 'FAILED' then 1 end)"),
    ('dbi_complaints', 'fct_dbi_complaints', 'date_filed', 'count(*)'),
    ('dbi_complaints_with_notice', 'fct_dbi_complaints', 'date_filed', 'count(case when f.violation_item_count > 0 then 1 end)'),
    ('health_inspections', 'fct_health_inspections', 'inspection_date', 'count(*)'),
    ('health_closures', 'fct_health_inspections', 'inspection_date', "count(case when f.outcome = 'Closure' then 1 end)"),
    ('speed_camera_warnings', 'fct_speed_camera_daily', 'enforcement_date', 'sum(f.warnings_issued)'),
    ('speed_camera_citations', 'fct_speed_camera_daily', 'enforcement_date', 'sum(f.citations_issued)'),
] %}
with expected as (
    {% for measure, fact, date_column, expr in measures %}
    select
        '{{ measure }}' as measure_name,
        {{ trunc_month('f.' ~ date_column) }} as activity_month,
        coalesce(nh.neighborhood_name, 'Unknown') as neighborhood_name,
        f.tenant_id as tenant_id,
        {{ cast_dbl(expr) }} as measure_value
    from {{ ref(fact) }} f
    left join {{ ref('dim_geo_hierarchy') }} g on f.geo_id = g.geo_id
    left join {{ ref('dim_neighborhoods') }} nh on g.neighborhood_id = nh.neighborhood_id
    group by 2, 3, 4
    {% if not measure.startswith('speed_camera') %}having {{ expr }} <> 0{% endif %}
    {% if not loop.last %}union all{% endif %}
    {% endfor %}
),
actual as (
    {% for measure, fact, date_column, expr in measures %}
    select
        '{{ measure }}' as measure_name,
        activity_month,
        neighborhood_name,
        tenant_id,
        {{ cast_dbl(measure) }} as measure_value
    from {{ ref('legacy_mart_enforcement_monthly') }}
    where {{ measure }} {{ 'is not null' if measure.startswith('speed_camera') else '<> 0' }}
    {% if not loop.last %}union all{% endif %}
    {% endfor %}
)
select e.measure_name, e.activity_month, e.neighborhood_name, e.tenant_id, e.measure_value as expected_value, a.measure_value as actual_value
from expected e
full outer join actual a
    on e.measure_name = a.measure_name
   and e.activity_month = a.activity_month
   and e.neighborhood_name = a.neighborhood_name
   and e.tenant_id = a.tenant_id
where e.measure_value is null
   or a.measure_value is null
   or abs(e.measure_value - a.measure_value) > 0.005

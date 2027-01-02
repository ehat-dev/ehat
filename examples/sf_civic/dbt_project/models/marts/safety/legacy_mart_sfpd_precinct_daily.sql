{{ config(materialized='table') }}

-- Domain Legacy Mart (Public Safety -> `sf_civic_marts_safety`):
-- Daily SFPD police precinct & offense-category incident rollup verifying non-additive
-- `COUNT(DISTINCT incident_id)` migration alongside offense-row volume, online filings,
-- and signalized-intersection enrichment.
-- Migrates to native MetricFlow export `sf_civic_exports.mf_export_sfpd_precinct_daily`.
with geo as (
    select
        g.geo_id as geo_id,
        coalesce(pr.precinct_name, 'UNKNOWN') as precinct_name
    from {{ ref('dim_geo_hierarchy') }} g
    left join {{ ref('dim_police_precincts') }} pr
        on g.precinct_id = pr.precinct_id
)

select
    f.incident_date as metric_date,
    coalesce(g.precinct_name, 'UNKNOWN') as precinct_name,
    coalesce(f.incident_category, 'Unknown') as incident_category,
    f.tenant_id as tenant_id,
    count(distinct f.incident_id) as sfpd_incident_count,
    count(*) as offense_row_count,
    sum(f.is_filed_online) as online_filed_rows,
    sum(coalesce(ix.has_traffic_signal, 0)) as signalized_intersection_rows
from {{ ref('fct_sfpd_incidents') }} f
left join geo g
    on f.geo_id = g.geo_id
left join {{ ref('dim_intersections') }} ix
    on f.intersection_cnn = ix.intersection_cnn
group by 1, 2, 3, 4

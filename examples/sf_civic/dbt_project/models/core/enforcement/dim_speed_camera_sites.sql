{{ config(materialized='table') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- One row per camera direction seen in the loaded window; empty when the window has no camera data.
select
    site_id,
    camera_location,
    posted_speed_mph,
    first_report_date,
    first_citation_date,
    geo_id,
    tenant_id,
    'MTA' as department_code
from (
    select
        d.site_id as site_id,
        d.camera_location as camera_location,
        d.posted_speed_mph as posted_speed_mph,
        d.geo_id as geo_id,
        d.tenant_id as tenant_id,
        min(d.enforcement_date) over (partition by d.site_id) as first_report_date,
        min(case when d.citations_issued > 0 then d.enforcement_date end) over (partition by d.site_id) as first_citation_date,
        row_number() over (partition by d.site_id order by d.enforcement_date desc) as rn
    from {{ ref('int_speed_camera_daily') }} d
) s
where rn = 1

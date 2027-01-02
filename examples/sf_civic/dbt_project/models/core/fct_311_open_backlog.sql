{{ config(materialized='incremental', unique_key='backlog_snapshot_key') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- Semi-additive daily open 311 case backlog snapshot at (snapshot_date, geo_id, tenant_id) grain.
-- Summable across geographic dimensions on a single snapshot_date, NEVER summable across days!
select
    backlog_snapshot_key,
    snapshot_date,
    weather_date,
    geo_id,
    tenant_id,
    open_case_backlog_count,
    'DPW' as department_code
from {{ ref('int_311_open_backlog') }}

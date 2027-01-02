{{ config(materialized='incremental', unique_key='project_tier_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- Income-tier columns of the affordable pipeline as rows; tiers with no units are omitted.
{%- set tiers = [20, 30, 40, 50, 55, 60, 80, 90, 100, 105, 110, 120, 130, 150, 'undeclared'] %}
{%- for p in tiers %}
{% if not loop.first %}union all
{% endif %}
select
    concat(project_id, '|{{ p }}') as project_tier_id,
    project_id,
    '{{ p }}' as income_tier,
    {{ null_int() if p == 'undeclared' else p }} as ami_percent,
    units_ami_{{ p }} as tier_units,
    snapshot_date,
    geo_id,
    tenant_id,
    'MYR' as department_code
from {{ ref('int_affordable_housing_pipeline') }}
where units_ami_{{ p }} > 0
{%- endfor %}

-- A flag that looks up another record may use records of the same tenant only. Otherwise a row tells its reader about data
-- that belongs to another tenant.
with rolls as (
    select distinct concat(parcel_number, '|', tenant_id) as parcel_tenant
    from {{ ref('fct_property_tax_rolls') }}
),
prior_rolls as (
    select concat(parcel_number, '|', tenant_id, '|', {{ to_str('closed_roll_year + 1') }}) as parcel_tenant_roll
    from {{ ref('fct_property_tax_rolls') }}
    where land_improvement_usd > 0
),
pipeline as (
    select distinct concat(parcel_number, '|', tenant_id) as pipeline_key
    from {{ ref('fct_development_pipeline') }}
    where parcel_number is not null
    union all
    select distinct concat(case_no, '|', tenant_id) as pipeline_key
    from {{ ref('fct_development_pipeline') }}
    where case_no is not null
)

select 'has_prior_value' as flag, count(*) as n
from {{ ref('fct_property_tax_rolls') }} f
left join prior_rolls p
    on concat(f.parcel_number, '|', f.tenant_id, '|', {{ to_str('f.closed_roll_year') }}) = p.parcel_tenant_roll
where f.has_prior_value <> case when p.parcel_tenant_roll is not null then 1 else 0 end
having count(*) > 0
union all
select 'is_on_tax_roll' as flag, count(*) as n
from {{ ref('fct_housing_production') }} h
left join rolls r
    on concat(h.parcel_number, '|', h.tenant_id) = r.parcel_tenant
where h.is_on_tax_roll <> case when r.parcel_tenant is not null then 1 else 0 end
having count(*) > 0
union all
select 'is_in_development_pipeline' as flag, count(*) as n
from {{ ref('fct_affordable_housing_pipeline') }} a
left join pipeline p1
    on concat(a.parcel_number, '|', a.tenant_id) = p1.pipeline_key
left join pipeline p2
    on concat(a.planning_case_number, '|', a.tenant_id) = p2.pipeline_key
where a.is_in_development_pipeline <> case when p1.pipeline_key is not null or p2.pipeline_key is not null then 1 else 0 end
having count(*) > 0

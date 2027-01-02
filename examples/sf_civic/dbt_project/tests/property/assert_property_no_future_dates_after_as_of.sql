-- Point-in-time replay must not show a fact dated after the as-of day, nor a snapshot published after it, whose statuses and
-- flags carry no date of their own. Planned completion dates are estimates and stay.
{%- set dates = {
    'fct_property_tax_rolls': ['roll_start_date', 'last_transfer_date'],
    'fct_property_exemptions': ['roll_start_date'],
    'fct_parcel_roll_years': ['roll_start_date'],
    'fct_development_pipeline': ['snapshot_date', 'status_date', 'planning_approved_date'],
    'fct_affordable_housing_pipeline': ['snapshot_date', 'building_permit_issued_date'],
    'fct_affordable_income_tiers': ['snapshot_date'],
    'fct_housing_production': ['completion_date', 'first_completion_date', 'issued_date', 'authorization_date']
} %}
{%- for t, cols in dates.items() %}{% for c in cols %}
select '{{ t }}.{{ c }}' as future_column, count(*) as n
from {{ ref(t) }}
where {{ c }} > {{ sf_civic_as_of_cutoff() }}
having count(*) > 0
{% if not loop.last %}union all{% endif %}{% endfor %}{% if not loop.last %}union all{% endif %}{% endfor %}
{%- for t, src in {
    'fct_development_pipeline': 'raw_development_pipeline',
    'fct_affordable_housing_pipeline': 'raw_affordable_housing_pipeline'
}.items() %}
union all
select '{{ t }} published' as future_column, count(*) as n
from {{ ref(t) }} f
cross join (select max({{ to_dt('published_at') }}) as published_date from {{ source('sf_civic_raw', src) }}) p
where p.published_date > {{ sf_civic_as_of_cutoff() }}
having count(*) > 0
{%- endfor %}

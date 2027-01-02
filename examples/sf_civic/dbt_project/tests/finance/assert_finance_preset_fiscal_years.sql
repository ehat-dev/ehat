-- Each preset loads whole fiscal years: none missing, none extra. Replays require closed periods for actuals and pay.
-- A light suite leaves the sources it does not need empty.
{% set preset_years = {'dev': [2026, 2027], 'medium': [2024, 2025], 'full': [2024, 2025, 2026], 'recent': [2026, 2027], 'full_through_2026': [2024, 2025, 2026, 2027]} %}
{% set models = {'budget': 'stg_city_budget', 'actuals': 'stg_city_spending_revenue', 'vouchers': 'stg_vendor_payments_monthly', 'compensation': 'stg_employee_compensation_agg'} %}
{# Pay for fiscal year 2027 is not published yet. In a replay a year that has begun may have no complete voucher month. #}
{% set as_of = var('sf_civic_as_of', '') %}
{% set last_year = finance_fiscal_year_of(as_of) | int if as_of else 9999 %}
with expected as (
    {% for preset, years in preset_years.items() %}{% set last_preset = loop.last %}
    {% for source_name in models %}{% set last_source = loop.last %}
    {% for year in years %}
    select
        '{{ preset }}' as preset, '{{ source_name }}' as source_name, {{ year }} as fiscal_year,
        {{ 0 if (source_name == 'compensation' and year == 2027) or (source_name == 'vouchers' and as_of)
              or (source_name in ('actuals', 'compensation') and as_of and (year ~ '-06-30') > as_of)
              or year > last_year else 1 }} as is_required
    {% if not (last_preset and last_source and loop.last) %}union all{% endif %}
    {% endfor %}{% endfor %}{% endfor %}
),
loaded as (
    {% for source_name, model in models.items() %}
    select distinct m.preset as preset, '{{ source_name }}' as source_name, l.fiscal_year as fiscal_year
    from {{ ref(model) }} l
    cross join sf_civic_raw._sf_civic_preset_meta m
    {% if not loop.last %}union all{% endif %}
    {% endfor %}
),
loaded_sources as (
    select distinct preset, source_name from loaded
)
select 'extra' as problem, l.source_name as source_name, l.fiscal_year as fiscal_year
from loaded l
left join expected e on e.preset = l.preset and e.source_name = l.source_name and e.fiscal_year = l.fiscal_year
where e.preset is null and l.preset in ({% for preset in preset_years %}'{{ preset }}'{% if not loop.last %}, {% endif %}{% endfor %})
union all
select 'missing' as problem, e.source_name as source_name, e.fiscal_year as fiscal_year
from expected e
inner join loaded_sources s on s.preset = e.preset and s.source_name = e.source_name
left join loaded l on l.preset = e.preset and l.source_name = e.source_name and l.fiscal_year = e.fiscal_year
where l.preset is null and e.is_required = 1

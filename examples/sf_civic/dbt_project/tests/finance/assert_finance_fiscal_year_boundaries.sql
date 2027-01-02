-- The fiscal-year rules on both sides of 30 June, for fixed days, so the result does not depend on the data loaded.
{% set cases = [
    ('2027', '2027-06-29', 1, 1), ('2027', '2027-06-30', 0, 1), ('2027', '2027-07-01', 0, 1),
    ('2028', '2027-06-30', 1, 0), ('2028', '2027-07-01', 1, 1),
    ('2025', '2024-12-31', 1, 1), ('2026', '2024-12-31', 1, 0)
] %}
{% for year, day, is_partial, has_begun in cases %}
select '{{ year }}' as fiscal_year, '{{ day }}' as day
from (select '{{ year }}' as fiscal_year) y
where {{ finance_is_partial_fiscal_year('fiscal_year', day) }} <> {{ is_partial }}
   or {{ bool_flag(finance_year_has_begun('fiscal_year', day)) }} <> {{ has_begun }}
   or {{ bool_flag(finance_closed_for_replay('fiscal_year', day)) }} <> {{ 1 - is_partial }}
{% if not loop.last %}union all{% endif %}
{% endfor %}

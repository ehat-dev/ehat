{% test unique_combination(model, combination_of_columns) %}
-- 3-engine portable composite-grain uniqueness test (ClickHouse, DuckDB, Postgres 17).
select
    {% for col in combination_of_columns %}
    {{ col }}{% if not loop.last %},{% endif %}
    {% endfor %},
    count(*) as dup_count
from {{ model }}
group by
    {% for col in combination_of_columns %}
    {{ col }}{% if not loop.last %},{% endif %}
    {% endfor %}
having count(*) > 1
{% endtest %}

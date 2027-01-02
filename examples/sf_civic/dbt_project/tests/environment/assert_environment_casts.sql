-- A raw value that is present but does not parse would turn into a silent NULL.
{% set checks = [
    ('raw_street_trees', 'treeid', 'stg_street_trees', 'tree_id'),
    ('raw_street_trees', 'planteddate', 'stg_street_trees', 'planted_date'),
    ('raw_street_trees', 'mapdbh', 'stg_street_trees', 'diameter_in'),
    ('raw_street_trees', 'latitude', 'stg_street_trees', 'latitude'),
    ('raw_street_trees', 'longitude', 'stg_street_trees', 'longitude'),
    ('raw_street_trees', 'supervisordistrict', 'stg_street_trees', 'supervisor_district_num'),
    ('raw_street_trees', 'cnn', 'stg_street_trees', 'block_cnn'),
    ('raw_sfo_passengers', 'activity_period_start_date', 'stg_sfo_passengers', 'activity_month'),
    ('raw_sfo_passengers', 'passenger_count', 'stg_sfo_passengers', 'passenger_count'),
    ('raw_sfo_landings', 'activity_period_start_date', 'stg_sfo_landings', 'activity_month'),
    ('raw_sfo_landings', 'landing_count', 'stg_sfo_landings', 'landing_count'),
    ('raw_sfo_landings', 'total_landed_weight', 'stg_sfo_landings', 'landed_weight_lb'),
] %}
{# Zero means "none" in these two columns, so staging turns it into NULL on purpose #}
{% set zero_is_null = ['cnn', 'supervisordistrict'] %}
{% set visible = {
    'raw_street_trees': environment_tree_is_known(to_dt('planteddate')),
    'raw_sfo_passengers': environment_month_has_ended(to_dt('activity_period_start_date')),
    'raw_sfo_landings': environment_month_has_ended(to_dt('activity_period_start_date')),
} %}
with checks as (
    {% for raw_table, raw_column, model, column in checks %}
    {% set raw_value = norm_str(raw_column) %}
    select
        '{{ model }}.{{ column }}' as column_name,
        (
            select count({% if raw_column in zero_is_null %}nullif(trim(leading '0' from {{ raw_value }}), ''){% else %}{{ raw_value }}{% endif %})
            from {{ source('sf_civic_environment_raw', raw_table) }}
            where {{ visible.get(raw_table, '1 = 1') }}
        ) as raw_values,
        (select count({{ column }}) from {{ ref(model) }}) as typed_values
    {% if not loop.last %}union all{% endif %}
    {% endfor %}
)
select * from checks
where raw_values != typed_values

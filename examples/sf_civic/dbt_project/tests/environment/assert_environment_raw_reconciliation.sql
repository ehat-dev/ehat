-- Fails when a fact's rows or additive totals differ from the raw strings.
with checks as (
    select 'passengers_rows' as check_name,
        (select cast(count(*) as bigint) from {{ source('sf_civic_environment_raw', 'raw_sfo_passengers') }} where {{ environment_month_has_ended(to_dt('activity_period_start_date')) }}) as expected,
        (select cast(count(*) as bigint) from {{ ref('fct_sfo_passengers') }}) as actual
    union all
    select 'passengers_total',
        (select coalesce(sum({{ to_int('passenger_count') }}), 0) from {{ source('sf_civic_environment_raw', 'raw_sfo_passengers') }} where {{ environment_month_has_ended(to_dt('activity_period_start_date')) }}),
        (select coalesce(sum(passenger_count), 0) from {{ ref('fct_sfo_passengers') }})
    union all
    select 'landings_total',
        (select coalesce(sum({{ to_int('landing_count') }}), 0) from {{ source('sf_civic_environment_raw', 'raw_sfo_landings') }} where {{ environment_month_has_ended(to_dt('activity_period_start_date')) }}),
        (select coalesce(sum(landing_count), 0) from {{ ref('fct_sfo_landings') }})
    union all
    select 'landed_weight_total',
        (select coalesce(sum({{ to_int('total_landed_weight') }}), 0) from {{ source('sf_civic_environment_raw', 'raw_sfo_landings') }} where {{ environment_month_has_ended(to_dt('activity_period_start_date')) }}),
        (select coalesce(sum(landed_weight_lb), 0) from {{ ref('fct_sfo_landings') }})
    union all
    select 'street_trees_rows',
        (select cast(count(*) as bigint) from {{ source('sf_civic_environment_raw', 'raw_street_trees') }} where {{ environment_tree_is_known(to_dt('planteddate')) }}),
        (select cast(count(*) as bigint) from {{ ref('fct_street_trees') }})
)
select * from checks
where expected is null or actual is null or expected != actual

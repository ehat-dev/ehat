{% macro enforcement_days_between(start_date, end_date) -%}
  {%- if target.type == 'clickhouse' -%}
    dateDiff('day', {{ start_date }}, {{ end_date }})
  {%- elif target.type == 'postgres' -%}
    cast(({{ end_date }}) - ({{ start_date }}) as bigint)
  {%- else -%}
    date_diff('day', {{ start_date }}, {{ end_date }})
  {%- endif -%}
{%- endmacro %}

{# Dates that become known after the row's own event date (closures, notices) are not masked by --as-of at load time. #}
{% macro enforcement_known_date(expr) -%}
  {%- if var('sf_civic_as_of', '') -%}
    case when {{ expr }} <= {{ to_dt("'" ~ var('sf_civic_as_of') ~ "'") }} then {{ expr }} end
  {%- else -%}
    {{ expr }}
  {%- endif -%}
{%- endmacro %}

{# Values the publisher changes without a date (statuses, notice types) are unknown for a past day. #}
{% macro enforcement_undated(expr) -%}
  {%- if var('sf_civic_as_of', '') -%} {{ null_str() }} {%- else -%} {{ expr }} {%- endif -%}
{%- endmacro %}

{# Ids for sources with no natural key hash the raw text values, so they agree across engines. #}
{% macro enforcement_row_id(columns, sequence_column) -%}
  {%- set parts = [] -%}
  {%- for c in columns -%}
    {%- do parts.append("coalesce(" ~ c ~ ", '')") -%}
  {%- endfor -%}
  {%- do parts.append(to_str(sequence_column)) -%}
  {{ md5_hex("concat(" ~ parts | join(", '|', ") ~ ")") }}
{%- endmacro %}

{# '2510 FRANKLIN STREET' -> 2510. Intersections and texts without a leading number give null. #}
{% macro enforcement_house_number(address) -%}
  {{ to_int("case when position(' ' in " ~ address ~ ") > 1 then substr(" ~ address ~ ", 1, position(' ' in " ~ address ~ ") - 1) end") }}
{%- endmacro %}

{# '7TH STREET' -> '07TH ST', the spelling of dim_street_blocks.street_name. #}
{% macro enforcement_street_name(text) -%}
  {%- set street = "replace(" ~ text ~ ", '''', '')" -%}
  {%- set street = "case when " ~ street ~ " like '% STREET' then concat(substr(" ~ street ~ ", 1, length(" ~ street ~ ") - 7), ' ST') else " ~ street ~ " end" -%}
  case when substr({{ street }}, 1, 1) between '1' and '9' and substr({{ street }}, 2, 2) in ('ST', 'ND', 'RD', 'TH')
       then concat('0', {{ street }}) else {{ street }} end
{%- endmacro %}

{# Coordinates in steps of 0.00001 degree (about 1 m). #}
{% macro enforcement_point_key(coord) -%}
  {%- if target.type == 'clickhouse' -%}
    CAST(floor({{ coord }} * 100000.0 + 0.5) AS Nullable(Int64))
  {%- else -%}
    cast(floor({{ coord }} * 100000.0 + 0.5) as bigint)
  {%- endif -%}
{%- endmacro %}

{# Emits CTEs ending in `located`. `src` must expose `columns`, neighborhood_name and district_num. Neighborhood, district
   and tenant follow int_evictions: the publisher's own value first, then the block's. The block comes from `block_from`:
   - address_point: DBI publishes the city's own address coordinates, so the point leads to the address and its block;
   - street_range: number_low, number_high, number_parity (1 odd, 0 even) and street_name are looked up in the blocks'
     odd/even address ranges; of several blocks the one with the nearest midpoint wins;
   - none: the source has no location below neighborhood.
   Rows without such a match take the block with the nearest midpoint, which is often a block around the corner. #}
{% macro enforcement_locate(src, columns, block_from='address_point') -%}
{%- if block_from != 'none' %}
{{ nearest_block_by_geo(src, 'latitude', 'longitude', 'geo_nearest') }},
{%- endif %}
{%- if block_from == 'address_point' %}
address_blocks as (
    select
        {{ enforcement_point_key('a.latitude') }} as lat_key,
        {{ enforcement_point_key('a.longitude') }} as lon_key,
        min(a.block_cnn) as block_cnn
    from {{ ref('dim_addresses') }} a
    where a.block_cnn is not null
      and a.latitude is not null
      and a.longitude is not null
    group by 1, 2
),
{%- elif block_from == 'street_range' %}
street_sides as (
    select block_cnn, street_name, mid_lat, mid_lon, left_from_addr as low_number, left_to_addr as high_number
    from {{ ref('dim_street_blocks') }}
    where left_from_addr > 0
    union all
    select block_cnn, street_name, mid_lat, mid_lon, right_from_addr, right_to_addr
    from {{ ref('dim_street_blocks') }}
    where right_from_addr > 0
),
address_blocks as (
    select number_low, number_high, number_parity, street_name, lat_key, lon_key, block_cnn
    from (
        select
            a.number_low as number_low,
            a.number_high as number_high,
            a.number_parity as number_parity,
            a.street_name as street_name,
            a.lat_key as lat_key,
            a.lon_key as lon_key,
            d.block_cnn as block_cnn,
            row_number() over (
                partition by a.number_low, a.number_high, a.number_parity, a.street_name, a.lat_key, a.lon_key
                order by
                    (a.lat_key - d.mid_lat) * (a.lat_key - d.mid_lat) + 0.624 * (a.lon_key - d.mid_lon) * (a.lon_key - d.mid_lon) asc nulls last,
                    d.block_cnn asc
            ) as rn
        from (
            select distinct
                number_low, number_high, number_parity, street_name,
                coalesce(latitude, 0.0) as lat_key,
                coalesce(longitude, 0.0) as lon_key
            from {{ src }}
            where number_low is not null
        ) a
        inner join street_sides d
            on a.street_name = d.street_name
        where a.number_low <= d.high_number
          and a.number_high >= d.low_number
          and a.number_parity = d.low_number % 2
    ) ranked
    where rn = 1
),
{%- endif %}
placed as (
    select
        {%- for c in columns %}
        s.{{ c }} as {{ c }},
        {%- endfor %}
        {%- if block_from == 'none' %}
        {{ null_int() }} as block_cnn,
        {{ null_str() }} as block_source,
        nh_own.neighborhood_id as neighborhood_id,
        {{ null_str() }} as block_precinct_id,
        s.district_num as supervisor_district_num,
        {{ null_str() }} as block_tenant_id
        {%- else %}
        b.block_cnn as block_cnn,
        case when ab.block_cnn is not null then 'address' when gn.mapped_block_cnn is not null then 'nearest' end as block_source,
        coalesce(nh_own.neighborhood_id, b.neighborhood_id) as neighborhood_id,
        b.precinct_id as block_precinct_id,
        coalesce(s.district_num, b.supervisor_district_num) as supervisor_district_num,
        b.tenant_id as block_tenant_id
        {%- endif %}
    from {{ src }} s
    {%- if block_from != 'none' %}
    left join address_blocks ab
    {%- if block_from == 'address_point' %}
        on {{ enforcement_point_key('s.latitude') }} = ab.lat_key
       and {{ enforcement_point_key('s.longitude') }} = ab.lon_key
    {%- else %}
        on s.number_low = ab.number_low
       and s.number_high = ab.number_high
       and s.number_parity = ab.number_parity
       and s.street_name = ab.street_name
       and coalesce(s.latitude, 0.0) = ab.lat_key
       and coalesce(s.longitude, 0.0) = ab.lon_key
    {%- endif %}
    left join geo_nearest gn
        on s.latitude = gn.src_lat
       and s.longitude = gn.src_lon
    left join {{ ref('dim_street_blocks') }} b
        on coalesce(ab.block_cnn, gn.mapped_block_cnn) = b.block_cnn
    {%- endif %}
    left join {{ ref('dim_neighborhoods') }} nh_own
        on s.neighborhood_name = nh_own.neighborhood_name
),
located as (
    select
        {%- for c in columns %}
        p.{{ c }} as {{ c }},
        {%- endfor %}
        p.block_cnn as block_cnn,
        p.block_source as block_source,
        p.neighborhood_id as neighborhood_id,
        coalesce(nh.primary_precinct_id, p.block_precinct_id) as precinct_id,
        p.supervisor_district_num as supervisor_district_num,
        coalesce(
            nullif(nullif(sd.tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(nh.primary_tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(p.block_tenant_id, ''), 'tenant_sf_citywide'),
            'tenant_sf_citywide'
        ) as tenant_id
    from placed p
    left join {{ ref('dim_neighborhoods') }} nh
        on p.neighborhood_id = nh.neighborhood_id
    left join {{ ref('dim_supervisor_districts') }} sd
        on p.supervisor_district_num = sd.supervisor_district_num
)
{%- endmacro %}

{% macro enforcement_geo_id() -%}
  {{ geo_surrogate_id('block_cnn', 'neighborhood_id', 'precinct_id', 'supervisor_district_num') }}
{%- endmacro %}

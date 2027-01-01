{% macro generate_schema_name(custom_schema_name, node) -%}
  {%- if custom_schema_name is none -%}
    {{ target.schema }}
  {%- else -%}
    {{ custom_schema_name | trim }}
  {%- endif -%}
{%- endmacro %}

{% macro to_ts(expr) -%}
  {# Parse timezone-naive San Francisco local timestamps in America/Los_Angeles and normalize to UTC
     so elapsed-time calculations (diff_seconds) are accurate across DST transitions (e.g. 2025-03-09 & 2024-11-03).
     On ClickHouse, ambiguous fall-back DST wall-clock hours are normalized to fold=1 (later PST occurrence)
     to match DuckDB and Postgres 17 identically. #}
  {%- if target.type == 'clickhouse' -%}
    if(
      isNotNull({{ expr }})
      AND match(substring(trim(BOTH ' \t\n\r' FROM coalesce(toString({{ expr }}), '')), 1, 10), '^[0-9]{4}-[0-9]{2}-[0-9]{2}$')
      AND substring(trim(BOTH ' \t\n\r' FROM coalesce(toString({{ expr }}), '')), 1, 10) >= '1900-01-01'
      AND substring(trim(BOTH ' \t\n\r' FROM coalesce(toString({{ expr }}), '')), 1, 10) <= '2299-12-31',
      if(
        isNotNull(parseDateTime64BestEffortOrNull(trim(BOTH ' \t\n\r' FROM toString({{ expr }})), 3, 'America/Los_Angeles'))
        AND formatDateTime(
          toTimeZone(
            toTimeZone(parseDateTime64BestEffortOrNull(trim(BOTH ' \t\n\r' FROM toString({{ expr }})), 3, 'America/Los_Angeles'), 'UTC') + toIntervalSecond(3600),
            'America/Los_Angeles'
          ),
          '%Y-%m-%d %H:%i:%S'
        ) = formatDateTime(
          toTimeZone(
            toTimeZone(parseDateTime64BestEffortOrNull(trim(BOTH ' \t\n\r' FROM toString({{ expr }})), 3, 'America/Los_Angeles'), 'UTC'),
            'America/Los_Angeles'
          ),
          '%Y-%m-%d %H:%i:%S'
        ),
        toTimeZone(parseDateTime64BestEffortOrNull(trim(BOTH ' \t\n\r' FROM toString({{ expr }})), 3, 'America/Los_Angeles'), 'UTC') + toIntervalSecond(3600),
        toTimeZone(parseDateTime64BestEffortOrNull(trim(BOTH ' \t\n\r' FROM toString({{ expr }})), 3, 'America/Los_Angeles'), 'UTC')
      ),
      CAST(NULL AS Nullable(DateTime64(3, 'UTC')))
    )
  {%- elif target.type == 'postgres' -%}
    case
      when btrim(cast({{ expr }} as text), E' \t\n\r') ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}([ T]([01][0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9](\.[0-9]+)?)?)?$'
       and substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 1 for 10) between '1900-01-01' and '2299-12-31'
       and cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 6 for 2) as integer) between 1 and 12
       and cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 9 for 2) as integer) >= 1
       and cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 9 for 2) as integer) <= (
         case
           when cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 6 for 2) as integer) in (1, 3, 5, 7, 8, 10, 12) then 31
           when cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 6 for 2) as integer) in (4, 6, 9, 11) then 30
           when (
             cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 1 for 4) as integer) % 400 = 0
             or (
               cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 1 for 4) as integer) % 4 = 0
               and cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 1 for 4) as integer) % 100 != 0
             )
           ) then 29
           else 28
         end
       )
      then (cast(replace(btrim(cast({{ expr }} as text), E' \t\n\r'), 'T', ' ') as timestamp) AT TIME ZONE 'America/Los_Angeles')
      else null
    end
  {%- else -%}
    case
      when try_cast(trim(cast({{ expr }} as varchar), ' ' || chr(9) || chr(10) || chr(13)) as timestamp) between timestamp '1900-01-01 00:00:00' and timestamp '2299-12-31 23:59:59.999'
      then timezone('America/Los_Angeles', try_cast(trim(cast({{ expr }} as varchar), ' ' || chr(9) || chr(10) || chr(13)) as timestamp))
      else null
    end
  {%- endif -%}
{%- endmacro %}

{% macro to_dt(expr) -%}
  {%- if target.type == 'clickhouse' -%}
    if(
      isNotNull({{ expr }})
      AND match(substring(trim(BOTH ' \t\n\r' FROM coalesce(toString({{ expr }}), '')), 1, 10), '^[0-9]{4}-[0-9]{2}-[0-9]{2}$')
      AND substring(trim(BOTH ' \t\n\r' FROM coalesce(toString({{ expr }}), '')), 1, 10) >= '1900-01-01'
      AND substring(trim(BOTH ' \t\n\r' FROM coalesce(toString({{ expr }}), '')), 1, 10) <= '2299-12-31',
      toDate32OrNull(substring(trim(BOTH ' \t\n\r' FROM coalesce(toString({{ expr }}), '')), 1, 10)),
      CAST(NULL AS Nullable(Date32))
    )
  {%- elif target.type == 'postgres' -%}
    case
      when substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 1 for 10) ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
       and substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 1 for 10) between '1900-01-01' and '2299-12-31'
       and cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 6 for 2) as integer) between 1 and 12
       and cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 9 for 2) as integer) >= 1
       and cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 9 for 2) as integer) <= (
         case
           when cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 6 for 2) as integer) in (1, 3, 5, 7, 8, 10, 12) then 31
           when cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 6 for 2) as integer) in (4, 6, 9, 11) then 30
           when (
             cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 1 for 4) as integer) % 400 = 0
             or (
               cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 1 for 4) as integer) % 4 = 0
               and cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 1 for 4) as integer) % 100 != 0
             )
           ) then 29
           else 28
         end
       )
      then cast(substring(btrim(cast({{ expr }} as text), E' \t\n\r') from 1 for 10) as date)
      else null
    end
  {%- else -%}
    case
      when try_cast(substring(trim(cast({{ expr }} as varchar), ' ' || chr(9) || chr(10) || chr(13)), 1, 10) as date) between date '1900-01-01' and date '2299-12-31'
      then try_cast(substring(trim(cast({{ expr }} as varchar), ' ' || chr(9) || chr(10) || chr(13)), 1, 10) as date)
      else null
    end
  {%- endif -%}
{%- endmacro %}

{% macro to_int(expr) -%}
  {%- if target.type == 'clickhouse' -%}
    toInt64OrNull(replaceRegexpOne(trim(BOTH ' \t\n\r' FROM toString({{ expr }})), '\\.0+$', ''))
  {%- elif target.type == 'postgres' -%}
    case
      when regexp_replace(btrim(cast({{ expr }} as text), E' \t\n\r'), '\.0+$', '') ~ '^-?[0-9]+$'
       and cast(regexp_replace(btrim(cast({{ expr }} as text), E' \t\n\r'), '\.0+$', '') as numeric)
           between -9223372036854775808 and 9223372036854775807
      then cast(regexp_replace(btrim(cast({{ expr }} as text), E' \t\n\r'), '\.0+$', '') as bigint)
      else null
    end
  {%- else -%}
    case
      when regexp_matches(
        regexp_replace(trim(cast({{ expr }} as varchar), ' ' || chr(9) || chr(10) || chr(13)), '\.0+$', ''),
        '^-?[0-9]+$'
      )
      then try_cast(
        regexp_replace(trim(cast({{ expr }} as varchar), ' ' || chr(9) || chr(10) || chr(13)), '\.0+$', '')
        as bigint
      )
      else null
    end
  {%- endif -%}
{%- endmacro %}

{% macro to_dbl(expr) -%}
  {# Uniform strict floating-point grammar across ClickHouse, DuckDB, and Postgres:
     accepts optional leading '-', integer/decimal mantissa, and optional exponent |exp| <= 300;
     uniformly rejects '+1.25', '1.', 'Inf', '-Inf', 'NaN', and overflowing values (abs > 1e300). #}
  {%- if target.type == 'clickhouse' -%}
    if(
      isNotNull({{ expr }})
      AND match(
        trim(BOTH ' \t\n\r' FROM toString({{ expr }})),
        '^-?([0-9]+(\\.[0-9]+)?|\\.[0-9]+)([eE][+-]?0*([0-2]?[0-9]{1,2}|300))?$'
      )
      AND isFinite(coalesce(toFloat64OrNull(trim(BOTH ' \t\n\r' FROM toString({{ expr }}))), toFloat64('inf')))
      AND abs(coalesce(toFloat64OrNull(trim(BOTH ' \t\n\r' FROM toString({{ expr }}))), toFloat64('inf'))) <= 1e300,
      toFloat64OrNull(trim(BOTH ' \t\n\r' FROM toString({{ expr }}))),
      CAST(NULL AS Nullable(Float64))
    )
  {%- elif target.type == 'postgres' -%}
    case
      when btrim(cast({{ expr }} as text), E' \t\n\r') ~ '^-?([0-9]+(\.[0-9]+)?|\.[0-9]+)([eE][+-]?0*([0-2]?[0-9]{1,2}|300))?$'
       and abs(cast(btrim(cast({{ expr }} as text), E' \t\n\r') as numeric)) <= 1e305
       and abs(cast(btrim(cast({{ expr }} as text), E' \t\n\r') as double precision)) <= 1e300
      then cast(btrim(cast({{ expr }} as text), E' \t\n\r') as double precision)
      else null
    end
  {%- else -%}
    case
      when regexp_matches(
        trim(cast({{ expr }} as varchar), ' ' || chr(9) || chr(10) || chr(13)),
        '^-?([0-9]+(\.[0-9]+)?|\.[0-9]+)([eE][+-]?0*([0-2]?[0-9]{1,2}|300))?$'
      )
       and isfinite(try_cast(trim(cast({{ expr }} as varchar), ' ' || chr(9) || chr(10) || chr(13)) as double))
       and abs(try_cast(trim(cast({{ expr }} as varchar), ' ' || chr(9) || chr(10) || chr(13)) as double)) <= 1e300
      then try_cast(trim(cast({{ expr }} as varchar), ' ' || chr(9) || chr(10) || chr(13)) as double)
      else null
    end
  {%- endif -%}
{%- endmacro %}

{% macro to_dec(expr, precision=18, scale=2) -%}
  {# Exact fixed-point DECIMAL(precision, scale) for financial/USD measures with ONE uniform grammar across
     ClickHouse, DuckDB, and Postgres: ^-?([0-9]+(\.[0-9]+)?|\.[0-9]+)$ (rejects '+1.25', '1.', '1e3' everywhere). #}
  {%- if target.type == 'clickhouse' -%}
    if(
      isNotNull({{ expr }})
      AND match(
        trim(BOTH ' \t\n\r' FROM toString({{ expr }})),
        '^-?([0-9]+(\\.[0-9]+)?|\\.[0-9]+)$'
      ),
      toDecimal64OrNull(
        replaceRegexpOne(trim(BOTH ' \t\n\r' FROM toString({{ expr }})), '^(-?)\\.', '\\10.'),
        {{ scale }}
      ),
      CAST(NULL AS Nullable(Decimal({{ precision }}, {{ scale }})))
    )
  {%- elif target.type == 'postgres' -%}
    case
      when btrim(cast({{ expr }} as text), E' \t\n\r') ~ '^-?([0-9]+(\.[0-9]+)?|\.[0-9]+)$'
       and abs(round(cast(btrim(cast({{ expr }} as text), E' \t\n\r') as numeric), {{ scale }})) < power(cast(10 as numeric), {{ precision - scale }})
      then cast(btrim(cast({{ expr }} as text), E' \t\n\r') as numeric({{ precision }}, {{ scale }}))
      else null
    end
  {%- else -%}
    case
      when regexp_matches(
        trim(cast({{ expr }} as varchar), ' ' || chr(9) || chr(10) || chr(13)),
        '^-?([0-9]+(\.[0-9]+)?|\.[0-9]+)$'
      )
      then try_cast(trim(cast({{ expr }} as varchar), ' ' || chr(9) || chr(10) || chr(13)) as decimal({{ precision }}, {{ scale }}))
      else null
    end
  {%- endif -%}
{%- endmacro %}

{% macro dec_zero(precision=18, scale=2) -%}
  {%- if target.type == 'clickhouse' -%}
    toDecimal64('0.00', {{ scale }})
  {%- elif target.type == 'postgres' -%}
    cast(0.00 as numeric({{ precision }}, {{ scale }}))
  {%- else -%}
    cast(0.00 as decimal({{ precision }}, {{ scale }}))
  {%- endif -%}
{%- endmacro %}

{% macro cast_dbl(expr) -%}
  {%- if target.type == 'clickhouse' -%}
    CAST({{ expr }} AS Nullable(Float64))
  {%- elif target.type == 'postgres' -%}
    cast({{ expr }} as double precision)
  {%- else -%}
    cast({{ expr }} as double)
  {%- endif -%}
{%- endmacro %}

{% macro sha256_hex(expr) -%}
  {%- if target.type == 'clickhouse' -%}
    lower(hex(SHA256(toString({{ expr }}))))
  {%- elif target.type == 'postgres' -%}
    encode(sha256(convert_to(cast({{ expr }} as text), 'UTF8')), 'hex')
  {%- else -%}
    sha256(cast({{ expr }} as varchar))
  {%- endif -%}
{%- endmacro %}

{% macro to_str(expr) -%}
  {%- if target.type == 'clickhouse' -%}
    toString({{ expr }})
  {%- elif target.type == 'postgres' -%}
    cast({{ expr }} as text)
  {%- else -%}
    cast({{ expr }} as varchar)
  {%- endif -%}
{%- endmacro %}

{% macro md5_hex(expr) -%}
  {%- if target.type == 'clickhouse' -%}
    lower(hex(MD5(toString({{ expr }}))))
  {%- else -%}
    md5(cast({{ expr }} as varchar))
  {%- endif -%}
{%- endmacro %}

{% macro neighborhood_surrogate_id(name_expr) -%}
  case
    when {{ norm_str(name_expr) }} is null then {{ null_str() }}
    else concat('nh_', substr({{ md5_hex("lower(coalesce(" ~ norm_str(name_expr) ~ ", ''))") }}, 1, 12))
  end
{%- endmacro %}

{% macro precinct_surrogate_id(name_expr) -%}
  case
    when {{ norm_str(name_expr) }} is null then {{ null_str() }}
    else concat('prec_', substr({{ md5_hex("lower(coalesce(" ~ norm_str(name_expr) ~ ", ''))") }}, 1, 12))
  end
{%- endmacro %}

{% macro geo_surrogate_id(block_expr, nh_id_expr, prec_id_expr, dist_expr) -%}
  concat(
    'geo_',
    substr(
      {{ md5_hex(
        "concat(coalesce(" ~ to_str(block_expr) ~ ", '__NULL__'), '|', coalesce(" ~ to_str(nh_id_expr) ~ ", '__NULL__'), '|', coalesce(" ~ to_str(prec_id_expr) ~ ", '__NULL__'), '|', coalesce(" ~ to_str(dist_expr) ~ ", '__NULL__'))"
      ) }},
      1,
      16
    )
  )
{%- endmacro %}

{% macro geo_grain_label(block_expr, nh_id_expr, prec_id_expr, dist_expr) -%}
  case
    when {{ block_expr }} is not null then 'block'
    when {{ nh_id_expr }} is not null then 'neighborhood'
    when {{ prec_id_expr }} is not null then 'precinct'
    when {{ dist_expr }} is not null then 'supervisor_district'
    else 'citywide_unknown'
  end
{%- endmacro %}

{% macro diff_seconds(start_ts, end_ts) -%}
  {# Standardize all 3 engines to exact second-boundary difference (matches ClickHouse & DuckDB dateDiff('second', a, b)). #}
  {%- if target.type == 'clickhouse' -%}
    dateDiff('second', {{ start_ts }}, {{ end_ts }})
  {%- elif target.type == 'postgres' -%}
    cast(floor(extract(epoch from {{ end_ts }})) - floor(extract(epoch from {{ start_ts }})) as bigint)
  {%- else -%}
    date_diff('second', {{ start_ts }}, {{ end_ts }})
  {%- endif -%}
{%- endmacro %}

{% macro trunc_week(dt_expr) -%}
  {%- if target.type == 'clickhouse' -%}
    toMonday({{ dt_expr }})
  {%- else -%}
    cast(date_trunc('week', {{ dt_expr }}) as date)
  {%- endif -%}
{%- endmacro %}

{% macro trunc_month(dt_expr) -%}
  {%- if target.type == 'clickhouse' -%}
    makeDate32(toYear({{ dt_expr }}), toMonth({{ dt_expr }}), 1)
  {%- else -%}
    cast(date_trunc('month', {{ dt_expr }}) as date)
  {%- endif -%}
{%- endmacro %}

{% macro add_days(dt_expr, n_days) -%}
  {%- if target.type == 'clickhouse' -%}
    addDays({{ dt_expr }}, {{ n_days }})
  {%- elif target.type == 'postgres' -%}
    cast({{ dt_expr }} + ({{ n_days }} * interval '1 day') as date)
  {%- else -%}
    cast({{ dt_expr }} + interval '{{ n_days }} day' as date)
  {%- endif -%}
{%- endmacro %}

{% macro norm_str(expr) -%}
  {%- if target.type == 'clickhouse' -%}
    nullIf(trim(BOTH ' \t\n\r' FROM toString({{ expr }})), '')
  {%- elif target.type == 'postgres' -%}
    nullif(btrim(cast({{ expr }} as text), E' \t\n\r'), '')
  {%- else -%}
    nullif(trim(cast({{ expr }} as varchar), ' ' || chr(9) || chr(10) || chr(13)), '')
  {%- endif -%}
{%- endmacro %}

{% macro norm_upper(expr) -%}
  {%- if target.type == 'clickhouse' -%}
    upperUTF8({{ norm_str(expr) }})
  {%- else -%}
    upper({{ norm_str(expr) }})
  {%- endif -%}
{%- endmacro %}

{% macro street_before_comma(expr) -%}
  {%- if target.type == 'clickhouse' -%}
    nullIf(trim(BOTH ' \t\n\r' FROM splitByChar(',', coalesce(toString({{ expr }}), ''))[1]), '')
  {%- elif target.type == 'postgres' -%}
    nullif(btrim(split_part(coalesce(cast({{ expr }} as text), ''), ',', 1), E' \t\n\r'), '')
  {%- else -%}
    nullif(trim(split_part(coalesce(cast({{ expr }} as varchar), ''), ',', 1), ' ' || chr(9) || chr(10) || chr(13)), '')
  {%- endif -%}
{%- endmacro %}

{% macro bool_flag(cond) -%}
  {%- if target.type == 'clickhouse' -%}
    if({{ cond }}, 1, 0)
  {%- else -%}
    case when {{ cond }} then 1 else 0 end
  {%- endif -%}
{%- endmacro %}

{% macro to_bool_flag(expr) -%}
  {{ bool_flag("lower(coalesce(" ~ norm_str(expr) ~ ", '')) in ('true', '1', 'y', 'yes')") }}
{%- endmacro %}

{% macro date_spine_days(start_date, end_date) -%}
  {%- if start_date > end_date -%}
    {{ exceptions.raise_compiler_error("date_spine_days: start_date (" ~ start_date ~ ") must be <= end_date (" ~ end_date ~ ")") }}
  {%- endif -%}
  {%- if target.type == 'clickhouse' -%}
    select addDays(toDate32('{{ start_date }}'), toInt32(number)) as date_day
    from numbers(toUInt64(dateDiff('day', toDate32('{{ start_date }}'), toDate32('{{ end_date }}')) + 1))
  {%- elif target.type == 'postgres' -%}
    select cast(gs as date) as date_day
    from generate_series(date '{{ start_date }}', date '{{ end_date }}', interval '1 day') as gs
  {%- else -%}
    select cast(gs as date) as date_day
    from generate_series(date '{{ start_date }}', date '{{ end_date }}', interval '1 day') as t(gs)
  {%- endif -%}
{%- endmacro %}

{% macro any_non_null(expr) -%}
  min({{ expr }})
{%- endmacro %}

{% macro geo_grid(coord_expr) -%}
  {%- if target.type == 'clickhouse' -%}
    CAST(floor({{ coord_expr }} * 500.0 + 0.5) AS Nullable(Int64))
  {%- else -%}
    cast(floor({{ coord_expr }} * 500.0 + 0.5) as bigint)
  {%- endif -%}
{%- endmacro %}

{# Only actual incident street names participate. Preserve both directions
   for 311's address strings and the primary/secondary roads in crash reports. #}
{% macro street_crossing_ctes() -%}
legs as (
    {% for side in ['from', 'to'] %}
    select
        {{ side }}_intersection_cnn as node_id,
        street_name, block_cnn, neighborhood_id, precinct_id,
        supervisor_district_num, tenant_id, election_precinct_id
    from {{ ref('dim_street_blocks') }}
    where {{ side }}_intersection_cnn is not null
    {% if not loop.last %}union all{% endif %}
    {% endfor %}
),
crossings as (
    select
        a.street_name as road_a,
        b.street_name as road_b,
        min(a.node_id) as crossing_id
    from legs a
    inner join legs b on a.node_id = b.node_id
    where a.street_name <> b.street_name
    group by a.street_name, b.street_name
    having count(distinct a.node_id) = 1
)
{%- endmacro %}

{% macro nearest_block_by_geo(src_cte, lat_col, lon_col, out_cte='geo_nearest_block') -%}
{%- set pg_mat = 'materialized ' if target.type == 'postgres' else '' -%}
{{ out_cte }}_pts as {{ pg_mat }}(
    select distinct
        {{ lat_col }} as src_lat,
        {{ lon_col }} as src_lon,
        {{ geo_grid(lat_col) }} as grid_lat,
        {{ geo_grid(lon_col) }} as grid_lon
    from {{ src_cte }}
    where {{ lat_col }} is not null
      and {{ lon_col }} is not null
),
{{ out_cte }}_offsets as (
    select -1 as dlat, -1 as dlon union all
    select -1, 0 union all
    select -1, 1 union all
    select 0, -1 union all
    select 0, 0 union all
    select 0, 1 union all
    select 1, -1 union all
    select 1, 0 union all
    select 1, 1
),
{{ out_cte }}_grid as {{ pg_mat }}(
    select
        b.geo_grid_lat + o.dlat as cell_lat,
        b.geo_grid_lon + o.dlon as cell_lon,
        b.block_cnn as block_cnn,
        b.mid_lat as mid_lat,
        b.mid_lon as mid_lon
    from {{ ref('dim_street_blocks') }} b
    cross join {{ out_cte }}_offsets o
    where b.geo_grid_lat is not null
      and b.geo_grid_lon is not null
      and b.mid_lat is not null
      and b.mid_lon is not null
),
{{ out_cte }} as {{ pg_mat }}(
    select
        src_lat,
        src_lon,
        mapped_block_cnn
    from (
        select
            p.src_lat as src_lat,
            p.src_lon as src_lon,
            g.block_cnn as mapped_block_cnn,
            row_number() over (
                partition by p.src_lat, p.src_lon
                order by
                    ((p.src_lat - g.mid_lat) * (p.src_lat - g.mid_lat)
                     + 0.624 * (p.src_lon - g.mid_lon) * (p.src_lon - g.mid_lon)) asc,
                    g.block_cnn asc
            ) as rn
        from {{ out_cte }}_pts p
        inner join {{ out_cte }}_grid g
            on p.grid_lat = g.cell_lat
           and p.grid_lon = g.cell_lon
    ) ranked
    where rn = 1
)
{%- endmacro %}

{% macro norm_neighborhood(expr) -%}
  case
    when {{ norm_str(expr) }} in ('None', 'NONE', 'N/A', 'San Francisco Bay', 'North Waterfront') then null
    when {{ norm_str(expr) }} = 'Financial District/South Beach' then 'Financial District'
    when {{ norm_str(expr) }} in ('Bayview District', 'Bayview Heights', 'Hunters Point') then 'Bayview Hunters Point'
    when {{ norm_str(expr) }} = 'Crocker Amazon' then 'Excelsior'
    else {{ norm_str(expr) }}
  end
{%- endmacro %}

{% macro norm_precinct(expr) -%}
  case
    when {{ norm_upper(expr) }} in ('OUT OF SF', 'UNASSIGNED', 'NONE', 'N/A') then null
    else {{ norm_upper(expr) }}
  end
{%- endmacro %}

{% macro null_str() -%}
  {%- if target.type == 'clickhouse' -%}CAST(NULL AS Nullable(String))
  {%- elif target.type == 'postgres' -%}cast(null as text)
  {%- else -%}cast(null as varchar){%- endif -%}
{%- endmacro %}

{% macro null_int() -%}
  {%- if target.type == 'clickhouse' -%}CAST(NULL AS Nullable(Int64)){%- else -%}cast(null as bigint){%- endif -%}
{%- endmacro %}

{% macro null_dbl() -%}
  {%- if target.type == 'clickhouse' -%}CAST(NULL AS Nullable(Float64))
  {%- elif target.type == 'postgres' -%}cast(null as double precision)
  {%- else -%}cast(null as double){%- endif -%}
{%- endmacro %}

{% macro null_dt() -%}
  {%- if target.type == 'clickhouse' -%}CAST(NULL AS Nullable(Date32)){%- else -%}cast(null as date){%- endif -%}
{%- endmacro %}

{% macro literal_backslash() -%}
  {%- if target.type == 'clickhouse' -%}char(92){%- else -%}chr(92){%- endif -%}
{%- endmacro %}

{% macro sf_civic_backlog_window_end() -%}
  {# Shared canonical 311 backlog snapshot window upper bound: least(sf_civic_window_end, sf_civic_as_of)
     when sf_civic_as_of is non-empty, else sf_civic_window_end. Used identically by fct_311_open_backlog
     and assert_311_backlog_recount so partial --as-of and post-window --as-of cutoffs never disagree. #}
  case
    when {{ to_dt("'" ~ var('sf_civic_as_of') ~ "'") }} is not null
     and {{ to_dt("'" ~ var('sf_civic_as_of') ~ "'") }} < {{ to_dt("'" ~ var('sf_civic_window_end') ~ "'") }}
    then {{ to_dt("'" ~ var('sf_civic_as_of') ~ "'") }}
    else {{ to_dt("'" ~ var('sf_civic_window_end') ~ "'") }}
  end
{%- endmacro %}

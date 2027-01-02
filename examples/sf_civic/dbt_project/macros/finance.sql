{% macro finance_fiscal_year_end(expr) -%}
  {{ to_dt(to_str(to_int(expr)) ~ " || '-06-30'") }}
{%- endmacro %}

{# The last day the data can describe: the day the files were fetched, or sf_civic_as_of if that is earlier. scripts/build.py
   passes the fetch date; a direct dbt build without it takes today. #}
{% macro finance_data_through() -%}
  {%- set as_of = var('sf_civic_as_of', '') -%}
  {%- set fetched = var('sf_civic_finance_data_through', run_started_at.strftime('%Y-%m-%d')) -%}
  {{ as_of if as_of and as_of < fetched else fetched }}
{%- endmacro %}

{# A fiscal year is partial while its 30 June lies after `through`. #}
{% macro finance_is_partial_fiscal_year(expr, through=none) -%}
  {{ bool_flag(finance_fiscal_year_end(expr) ~ " > " ~ to_dt("'" ~ (through or finance_data_through()) ~ "'")) }}
{%- endmacro %}

{# The fiscal year that `day` falls in: it starts on 1 July of the calendar year before. #}
{% macro finance_fiscal_year_of(day) -%}
  {{ day[:4] | int + (1 if day[5:7] | int >= 7 else 0) }}
{%- endmacro %}

{# A replay leaves out every fiscal year that starts after sf_civic_as_of. #}
{% macro finance_year_has_begun(expr, as_of=none) -%}
  {%- set day = as_of or var('sf_civic_as_of', '') -%}
  {%- if day -%} {{ to_int(expr) }} <= {{ finance_fiscal_year_of(day) }} {%- else -%} 1 = 1 {%- endif -%}
{%- endmacro %}

{# Annual actuals and pay cannot be truncated to a historical day within the fiscal year. Outside replay
   retain current-year postings with is_partial_fiscal_year. The adopted budget is known at the start. #}
{% macro finance_closed_for_replay(expr, as_of=none) -%}
  {%- set day = as_of or var('sf_civic_as_of', '') -%}
  {%- if day -%} {{ finance_fiscal_year_end(expr) }} <= {{ to_dt("'" ~ day ~ "'") }} {%- else -%} 1 = 1 {%- endif -%}
{%- endmacro %}

{# A month is known only once all of it lies on or before sf_civic_as_of, because its vouchers are already summed. #}
{% macro finance_month_is_known(month) -%}
  {%- set as_of = var('sf_civic_as_of', '') -%}
  {%- if as_of -%}
    {%- set next_day = modules.datetime.datetime.strptime(as_of, '%Y-%m-%d') + modules.datetime.timedelta(days=1) -%}
    {{ month }} < '{{ next_day.strftime('%Y-%m') }}'
  {%- else -%}
    1 = 1
  {%- endif -%}
{%- endmacro %}

{# Related government units are fiduciary funds and component units. In the actuals and voucher sources the publisher's
   flag follows the fund type exactly; the budget source has a broken flag, so its rows take the fund type rule. #}
{% macro finance_related_govt_units(fund_type_code) -%}
  case
    when {{ fund_type_code }} in ('AGNCY_FUNDS', 'CMPNT_UNTS', 'INVEST_TRST_FUND', 'PSN_OTHR_EMP_BEN', 'PVT_PURPS_TRST') then 'YES'
    when {{ fund_type_code }} in ('CPTL_PRJ', 'DEBT_SRVC', 'ENT_FUND', 'GEN_FUND', 'INTRL_SRVC', 'PERMA_FUND', 'SP_REV') then 'NO'
  end
{%- endmacro %}

{% macro finance_line_id(columns) -%}
  {%- set parts = [] -%}
  {%- for column in columns -%}
    {%- do parts.append("coalesce(" ~ norm_str(column) ~ ", '')") -%}
  {%- endfor -%}
  {{ md5_hex("concat(" ~ parts | join(", '|', ") ~ ")") }}
{%- endmacro %}

{# One row per code across several staging models. Labels and parents come from the first source in the list that names
   the code, and within it from the latest fiscal year loaded. A column a source lacks is read as null. #}
{% macro finance_code_dim(code, columns, sources) -%}
  with codes as (
    {% for source in sources %}
    select
      {{ code }} as {{ code }},
      {% for column in columns -%}
      {% if column in source[1] %}{{ column }}{% else %}{{ null_str() }}{% endif %} as {{ column }},
      {% endfor -%}
      {{ loop.index }} as source_priority,
      max(fiscal_year) as latest_fiscal_year
    from {{ ref(source[0]) }}
    where {{ code }} is not null
    group by {{ code }}{% for column in columns if column in source[1] %}, {{ column }}{% endfor %}
    {% if not loop.last %}union all{% endif %}
    {% endfor %}
  ),
  ranked as (
    select
      *,
      row_number() over (
        partition by {{ code }}
        order by
          case when {{ columns[0] }} is null then 1 else 0 end,
          source_priority,
          latest_fiscal_year desc
          {% for column in columns %}, {{ column }} asc nulls last{% endfor %}
      ) as code_rank
    from codes
  )
  select
    {{ code }},
    {% for column in columns %}{{ column }}{% if not loop.last %},{% endif %}
    {% endfor %}
  from ranked
  where code_rank = 1
{%- endmacro %}

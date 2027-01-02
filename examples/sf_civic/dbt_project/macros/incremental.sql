{# The feeds are replaceable snapshots. Cases close months after filing and a
   correction can move an event to another day. Reconcile complete keys and
   values so a late update or a deletion cannot slip behind a watermark. #}
{# dbt-clickhouse's standard delete+insert replaces every key supplied and
   cannot see deleted keys. Stage only the symmetric difference instead.
   Unchanged rows cancel, even with NULLs. A changed key has both signs.
   Keep the scratch data in staging, outside governed readers' schemas. #}
{% macro clickhouse__incremental_delete_insert(existing_relation, unique_key, incremental_predicates, is_distributed=False) %}
    {% set delta = existing_relation.incorporate(path={'schema': 'sf_civic_stg', 'identifier': this.identifier ~ '__delta'}) %}
    {% set columns = adapter.get_columns_in_relation(existing_relation) | map(attribute='quoted') | join(', ') %}
    {% do run_query('drop table if exists ' ~ delta) %}
    {% call statement('delta') %}
        create table {{ delta }} engine = MergeTree order by tuple() as
        select {{ columns }}, sum(__change) as __net
        from (
            select {{ columns }}, -1 as __change from {{ existing_relation }}
            union all
            select {{ columns }}, 1 as __change from ({{ sql }}) as incoming
        )
        group by {{ columns }}
        having __net != 0
    {% endcall %}
    {% if run_query('select count(*) from ' ~ delta).rows[0][0] == 0 %}
        {% call noop_statement('main', message='UNCHANGED', code='NOOP', rows_affected=0) %}
            {{ sql }}
        {% endcall %}
    {% else %}
        {% call statement('delete') %}
            delete from {{ existing_relation }} where {{ unique_key }} in
                (select {{ unique_key }} from {{ delta }} where __net < 0)
            settings lightweight_deletes_sync=2
        {% endcall %}
        {% call statement('main') %}
            insert into {{ existing_relation }} ({{ columns }})
            select {{ columns }} from {{ delta }} where __net > 0
        {% endcall %}
    {% endif %}
    {% do run_query('drop table ' ~ delta) %}
{% endmacro %}

{# Idempotent upserts and hard deletes on DuckDB and PostgreSQL 17. The adapter
   stages the incoming rows once. Only changed rows count as writes. #}
{% macro get_incremental_civic_merge_sql(arg_dict) %}
    {% set columns = arg_dict.dest_columns | map(attribute='quoted') | list %}
    {% set key = adapter.quote(arg_dict.unique_key) %}
    merge into {{ arg_dict.target_relation }} as prior
    using {{ arg_dict.temp_relation }} as incoming
    on prior.{{ key }} = incoming.{{ key }}
    when matched and (
        {% for c in columns %}
            prior.{{ c }} is distinct from incoming.{{ c }}{{ ' or' if not loop.last }}
        {% endfor %}
    ) then update set
        {% for c in columns %}{{ c }} = incoming.{{ c }}{% if not loop.last %}, {% endif %}{% endfor %}
    when not matched by source then delete
    when not matched then insert ({{ columns | join(', ') }})
        values ({% for c in columns %}incoming.{{ c }}{% if not loop.last %}, {% endif %}{% endfor %})
{% endmacro %}

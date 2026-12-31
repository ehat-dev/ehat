test_name: test_conversion_count_with_no_group_by
test_filename: test_conversion_metrics_to_sql.py
docstring:
  Test conversion metric with no group by data flow plan rendering.
sql_engine: ClickHouse
---
SELECT
  COALESCE(__buys_fill_nulls_with_0, 0) AS visit_buy_conversions
FROM (
  SELECT
    SUM(__buys_fill_nulls_with_0) AS __buys_fill_nulls_with_0
  FROM (
    SELECT DISTINCT
      FIRST_VALUE(subq_16.__visits) OVER (
        PARTITION BY
          subq_19.user
          , subq_19.metric_time__day
          , subq_19.mf_internal_uuid
        ORDER BY subq_16.metric_time__day DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
      ) AS __visits
      , FIRST_VALUE(subq_16.metric_time__day) OVER (
        PARTITION BY
          subq_19.user
          , subq_19.metric_time__day
          , subq_19.mf_internal_uuid
        ORDER BY subq_16.metric_time__day DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
      ) AS metric_time__day
      , FIRST_VALUE(subq_16.user) OVER (
        PARTITION BY
          subq_19.user
          , subq_19.metric_time__day
          , subq_19.mf_internal_uuid
        ORDER BY subq_16.metric_time__day DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
      ) AS user
      , subq_19.mf_internal_uuid AS mf_internal_uuid
      , subq_19.__buys_fill_nulls_with_0 AS __buys_fill_nulls_with_0
    FROM (
      SELECT
        toStartOfDay(ds) AS metric_time__day
        , user_id AS user
        , 1 AS __visits
      FROM ***************************.fct_visits visits_source_src_28000
    ) subq_16
    INNER JOIN (
      SELECT
        toStartOfDay(ds) AS metric_time__day
        , user_id AS user
        , 1 AS __buys_fill_nulls_with_0
        , generateUUIDv4() AS mf_internal_uuid
      FROM ***************************.fct_buys buys_source_src_28000
    ) subq_19
    ON
      (
        subq_16.user = subq_19.user
      ) AND (
        (
          subq_16.metric_time__day <= subq_19.metric_time__day
        ) AND (
          subq_16.metric_time__day > addDays(subq_19.metric_time__day, -7)
        )
      )
  ) subq_20
) subq_24
SETTINGS join_use_nulls = 1

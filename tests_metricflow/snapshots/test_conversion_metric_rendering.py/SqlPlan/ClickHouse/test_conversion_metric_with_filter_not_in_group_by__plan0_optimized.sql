test_name: test_conversion_metric_with_filter_not_in_group_by
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric.
sql_engine: ClickHouse
---
SELECT
  COALESCE(__buys_fill_nulls_with_0, 0) AS visit_buy_conversions
FROM (
  SELECT
    SUM(__buys_fill_nulls_with_0) AS __buys_fill_nulls_with_0
  FROM (
    SELECT DISTINCT
      FIRST_VALUE(subq_17.__visits) OVER (
        PARTITION BY
          subq_21.user
          , subq_21.metric_time__day
          , subq_21.mf_internal_uuid
        ORDER BY subq_17.metric_time__day DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
      ) AS __visits
      , FIRST_VALUE(subq_17.visit__referrer_id) OVER (
        PARTITION BY
          subq_21.user
          , subq_21.metric_time__day
          , subq_21.mf_internal_uuid
        ORDER BY subq_17.metric_time__day DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
      ) AS visit__referrer_id
      , FIRST_VALUE(subq_17.metric_time__day) OVER (
        PARTITION BY
          subq_21.user
          , subq_21.metric_time__day
          , subq_21.mf_internal_uuid
        ORDER BY subq_17.metric_time__day DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
      ) AS metric_time__day
      , FIRST_VALUE(subq_17.user) OVER (
        PARTITION BY
          subq_21.user
          , subq_21.metric_time__day
          , subq_21.mf_internal_uuid
        ORDER BY subq_17.metric_time__day DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
      ) AS user
      , subq_21.mf_internal_uuid AS mf_internal_uuid
      , subq_21.__buys_fill_nulls_with_0 AS __buys_fill_nulls_with_0
    FROM (
      SELECT
        visits AS __visits
        , visit__referrer_id
        , metric_time__day
        , subq_16.user
      FROM (
        SELECT
          toStartOfDay(ds) AS metric_time__day
          , user_id AS user
          , referrer_id AS visit__referrer_id
          , 1 AS visits
        FROM ***************************.fct_visits visits_source_src_28000
      ) subq_16
      WHERE visit__referrer_id = 'ref_id_01'
    ) subq_17
    INNER JOIN (
      SELECT
        toStartOfDay(ds) AS metric_time__day
        , user_id AS user
        , 1 AS __buys_fill_nulls_with_0
        , generateUUIDv4() AS mf_internal_uuid
      FROM ***************************.fct_buys buys_source_src_28000
    ) subq_21
    ON
      (
        subq_17.user = subq_21.user
      ) AND (
        (
          subq_17.metric_time__day <= subq_21.metric_time__day
        ) AND (
          subq_17.metric_time__day > addDays(subq_21.metric_time__day, -7)
        )
      )
  ) subq_22
) subq_26
SETTINGS join_use_nulls = 1

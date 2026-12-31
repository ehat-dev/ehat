test_name: test_conversion_metric_with_filter
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric.
sql_engine: ClickHouse
---
WITH fct_visits_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , user_id AS user
    , 1 AS __visits
  FROM ***************************.fct_visits
)

, fct_visits_rows_2 AS (
  SELECT
    metric_time__day
    , __visits AS visits
  FROM fct_visits_rows
)

, filtered_fct_visits AS (
  SELECT
    visits AS __visits
  FROM fct_visits_rows_2
  WHERE metric_time__day = '2020-01-01'
)

, overall_visits AS (
  SELECT
    SUM(__visits) AS __visits
  FROM filtered_fct_visits
)

, fct_buys_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , user_id AS user
    , 1 AS __buys
    , generateUUIDv4() AS mf_internal_uuid
  FROM ***************************.fct_buys
)

, fct_buys_with_fct_visits AS (
  SELECT DISTINCT
    FIRST_VALUE(fct_visits_rows.__visits) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS __visits
    , FIRST_VALUE(fct_visits_rows.metric_time__day) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__day
    , FIRST_VALUE(fct_visits_rows.user) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS user
    , fct_buys_rows.mf_internal_uuid AS mf_internal_uuid
    , fct_buys_rows.__buys AS __buys
  FROM fct_visits_rows
  INNER JOIN
    fct_buys_rows
  ON
    (
      fct_visits_rows.user = fct_buys_rows.user
    ) AND (
      (
        fct_visits_rows.metric_time__day <= fct_buys_rows.metric_time__day
      )
    )
)

, fct_buys_rows_2 AS (
  SELECT
    metric_time__day
    , __buys AS buys
  FROM fct_buys_with_fct_visits
)

, filtered_fct_buys AS (
  SELECT
    buys AS __buys
  FROM fct_buys_rows_2
  WHERE metric_time__day = '2020-01-01'
)

, overall_buys AS (
  SELECT
    SUM(__buys) AS __buys
  FROM filtered_fct_buys
)

SELECT
  CAST(MAX(overall_buys.__buys) AS Nullable(Float64)) / CAST(NULLIF(MAX(overall_visits.__visits), 0) AS Nullable(Float64)) AS visit_buy_conversion_rate
FROM overall_visits
CROSS JOIN
  overall_buys
SETTINGS join_use_nulls = 1

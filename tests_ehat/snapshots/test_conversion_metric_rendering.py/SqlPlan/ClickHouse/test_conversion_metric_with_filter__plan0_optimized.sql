test_name: test_conversion_metric_with_filter
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric.
sql_engine: ClickHouse
---
WITH overall_visits AS (
  SELECT
    CASE WHEN COUNT(*) > 0 THEN SUM(1) END AS __visits
  FROM ***************************.fct_visits
  WHERE toStartOfDay(ds) = '2020-01-01'
)

, fct_buys_with_fct_visits AS (
  SELECT
    toStartOfDay(fct_visits.ds) AS metric_time__day
    , fct_buys_rows.__buys AS __buys
    , ROW_NUMBER() OVER (
      PARTITION BY fct_buys_rows.mf_internal_uuid
      ORDER BY toStartOfDay(fct_visits.ds) DESC
    ) AS mf_internal_uuid__row_number
  FROM ***************************.fct_visits
  INNER JOIN (
    SELECT
      toStartOfDay(ds) AS metric_time__day
      , user_id AS user
      , 1 AS __buys
      , generateUUIDv4() AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
    ON fct_visits.user_id = fct_buys_rows.user
      AND toStartOfDay(fct_visits.ds) <= fct_buys_rows.metric_time__day
)

, overall_buys AS (
  SELECT
    CASE WHEN COUNT(*) > 0 THEN SUM(__buys) END AS __buys
  FROM fct_buys_with_fct_visits
  WHERE metric_time__day = '2020-01-01' AND mf_internal_uuid__row_number = 1
)

SELECT
  CAST(CASE WHEN COUNT(*) > 0 THEN MAX(overall_buys.__buys) END AS Nullable(Float64)) / CAST(NULLIF(CASE WHEN COUNT(*) > 0 THEN MAX(overall_visits.__visits) END, 0) AS Nullable(Float64)) AS visit_buy_conversion_rate
FROM overall_visits
CROSS JOIN overall_buys
SETTINGS join_use_nulls = 1

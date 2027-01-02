test_name: test_conversion_metric_with_different_time_dimension_grains
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric.
sql_engine: ClickHouse
---
WITH overall_visits AS (
  SELECT
    CASE WHEN COUNT(*) > 0 THEN SUM(1) END AS __visits
  FROM ***************************.fct_visits
)

, fct_buys_with_fct_visits AS (
  SELECT
    fct_buys_rows.__buys_month AS __buys_month
    , ROW_NUMBER() OVER (
      PARTITION BY fct_buys_rows.mf_internal_uuid
      ORDER BY toStartOfDay(fct_visits.ds) DESC
    ) AS mf_internal_uuid__row_number
  FROM ***************************.fct_visits
  INNER JOIN (
    SELECT
      toStartOfMonth(ds_month) AS metric_time__month
      , user_id AS user
      , 1 AS __buys_month
      , generateUUIDv4() AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
    ON fct_visits.user_id = fct_buys_rows.user
      AND toStartOfMonth(fct_visits.ds) <= fct_buys_rows.metric_time__month
      AND toStartOfMonth(fct_visits.ds) > addMonths(fct_buys_rows.metric_time__month, -1)
)

, overall_buys_month AS (
  SELECT
    CASE WHEN COUNT(*) > 0 THEN SUM(__buys_month) END AS __buys_month
  FROM fct_buys_with_fct_visits
  WHERE mf_internal_uuid__row_number = 1
)

SELECT
  CAST(CASE WHEN COUNT(*) > 0 THEN MAX(overall_buys_month.__buys_month) END AS Nullable(Float64)) / CAST(NULLIF(CASE WHEN COUNT(*) > 0 THEN MAX(overall_visits.__visits) END, 0) AS Nullable(Float64)) AS visit_buy_conversion_rate_with_monthly_conversion
FROM overall_visits
CROSS JOIN overall_buys_month
SETTINGS join_use_nulls = 1

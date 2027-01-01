test_name: test_conversion_metric_with_different_time_dimension_grains
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric.
sql_engine: ClickHouse
---
WITH fct_visits_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , toStartOfMonth(ds) AS metric_time__month
    , user_id AS user
    , 1 AS __visits
  FROM ***************************.fct_visits
)

, overall_visits AS (
  SELECT
    SUM(__visits) AS __visits
  FROM fct_visits_rows
)

, fct_visits_with_fct_buys AS (
  SELECT
    fct_buys_rows.__buys_month AS __buys_month
    , ROW_NUMBER() OVER (
      PARTITION BY fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
    ) AS mf_internal_uuid__row_number
  FROM fct_visits_rows
  INNER JOIN (
    SELECT
      toStartOfMonth(ds_month) AS metric_time__month
      , user_id AS user
      , 1 AS __buys_month
      , generateUUIDv4() AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      fct_visits_rows.user = fct_buys_rows.user
    ) AND (
      (
        fct_visits_rows.metric_time__month <= fct_buys_rows.metric_time__month
      ) AND (
        fct_visits_rows.metric_time__month > addMonths(fct_buys_rows.metric_time__month, -1)
      )
    )
)

, overall_buys_month AS (
  SELECT
    SUM(__buys_month) AS __buys_month
  FROM fct_visits_with_fct_buys
  WHERE mf_internal_uuid__row_number = 1
)

SELECT
  CAST(MAX(overall_buys_month.__buys_month) AS Nullable(Float64)) / CAST(NULLIF(MAX(overall_visits.__visits), 0) AS Nullable(Float64)) AS visit_buy_conversion_rate_with_monthly_conversion
FROM overall_visits
CROSS JOIN
  overall_buys_month
SETTINGS join_use_nulls = 1

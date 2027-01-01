test_name: test_conversion_metric_with_different_time_dimension_grains
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric.
sql_engine: BigQuery
---
WITH overall_visits AS (
  -- Read Elements From Semantic Model 'visits_source'
  -- Metric Time Dimension 'ds'
  SELECT
    SUM(1) AS __visits
  FROM ***************************.fct_visits
)

, fct_buys_with_fct_visits AS (
  -- Number the base events of each conversion, starting with the latest one
  SELECT
    fct_buys_rows.__buys_month AS __buys_month
    , ROW_NUMBER() OVER (
      PARTITION BY fct_buys_rows.mf_internal_uuid
      ORDER BY TIMESTAMP_TRUNC(fct_visits.ds, day) DESC
    ) AS mf_internal_uuid__row_number
  FROM ***************************.fct_visits
  INNER JOIN (
    -- Read Elements From Semantic Model 'buys_source'
    -- Metric Time Dimension 'ds_month'
    -- Add column with generated UUID
    SELECT
      TIMESTAMP_TRUNC(ds_month, month) AS metric_time__month
      , user_id AS user
      , 1 AS __buys_month
      , GENERATE_UUID() AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      fct_visits.user_id = fct_buys_rows.user
    ) AND (
      (
        TIMESTAMP_TRUNC(fct_visits.ds, month) <= fct_buys_rows.metric_time__month
      ) AND (
        TIMESTAMP_TRUNC(fct_visits.ds, month) > DATE_SUB(CAST(fct_buys_rows.metric_time__month AS DATETIME), INTERVAL 1 month)
      )
    )
)

, overall_buys_month AS (
  -- Find conversions for user within the range of 1 month
  SELECT
    SUM(__buys_month) AS __buys_month
  FROM fct_buys_with_fct_visits
  WHERE mf_internal_uuid__row_number = 1
)

SELECT
  CAST(MAX(overall_buys_month.__buys_month) AS FLOAT64) / CAST(NULLIF(MAX(overall_visits.__visits), 0) AS FLOAT64) AS visit_buy_conversion_rate_with_monthly_conversion
FROM overall_visits
CROSS JOIN
  overall_buys_month

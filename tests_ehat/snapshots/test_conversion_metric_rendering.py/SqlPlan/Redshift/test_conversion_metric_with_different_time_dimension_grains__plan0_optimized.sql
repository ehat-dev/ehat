test_name: test_conversion_metric_with_different_time_dimension_grains
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric.
sql_engine: Redshift
---
WITH fct_visits_rows AS (
  -- Read Elements From Semantic Model 'visits_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , DATE_TRUNC('month', ds) AS metric_time__month
    , user_id AS "user"
    , 1 AS __visits
  FROM ***************************.fct_visits
)

, overall_visits AS (
  SELECT
    SUM(__visits) AS __visits
  FROM fct_visits_rows
)

, fct_visits_with_fct_buys AS (
  -- Number the base events of each conversion, starting with the latest one
  SELECT
    fct_buys_rows.__buys_month AS __buys_month
    , ROW_NUMBER() OVER (
      PARTITION BY fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
    ) AS mf_internal_uuid__row_number
  FROM fct_visits_rows
  INNER JOIN (
    -- Read Elements From Semantic Model 'buys_source'
    -- Metric Time Dimension 'ds_month'
    -- Add column with generated UUID
    SELECT
      DATE_TRUNC('month', ds_month) AS metric_time__month
      , user_id AS "user"
      , 1 AS __buys_month
      , CAST(RANDOM()*100000000 AS INT)::VARCHAR || '-' || CAST(RANDOM()*100000000 AS INT)::VARCHAR || '-' || CAST(RANDOM()*100000000 AS INT)::VARCHAR AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      fct_visits_rows."user" = fct_buys_rows."user"
    ) AND (
      (
        fct_visits_rows.metric_time__month <= fct_buys_rows.metric_time__month
      ) AND (
        fct_visits_rows.metric_time__month > DATEADD(month, -1, fct_buys_rows.metric_time__month)
      )
    )
)

, overall_buys_month AS (
  -- Find conversions for user within the range of 1 month
  SELECT
    SUM(__buys_month) AS __buys_month
  FROM fct_visits_with_fct_buys
  WHERE mf_internal_uuid__row_number = 1
)

SELECT
  CAST(MAX(overall_buys_month.__buys_month) AS DOUBLE PRECISION) / CAST(NULLIF(MAX(overall_visits.__visits), 0) AS DOUBLE PRECISION) AS visit_buy_conversion_rate_with_monthly_conversion
FROM overall_visits
CROSS JOIN
  overall_buys_month

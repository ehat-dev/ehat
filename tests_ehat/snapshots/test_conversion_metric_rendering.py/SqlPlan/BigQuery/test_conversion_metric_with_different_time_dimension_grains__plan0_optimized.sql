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

, fct_visits_rows AS (
  -- Read Elements From Semantic Model 'visits_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , TIMESTAMP_TRUNC(ds, month) AS metric_time__month
    , user_id AS user
    , 1 AS __visits
  FROM ***************************.fct_visits
)

, fct_buys_with_fct_visits AS (
  -- Dedupe the fanout with mf_internal_uuid in the conversion data set
  SELECT DISTINCT
    FIRST_VALUE(fct_visits_rows.__visits) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__month
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS __visits
    , FIRST_VALUE(fct_visits_rows.metric_time__day) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__month
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__day
    , FIRST_VALUE(fct_visits_rows.metric_time__month) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__month
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__month
    , FIRST_VALUE(fct_visits_rows.user) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__month
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS user
    , fct_buys_rows.mf_internal_uuid AS mf_internal_uuid
    , fct_buys_rows.__buys_month AS __buys_month
  FROM fct_visits_rows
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
      fct_visits_rows.user = fct_buys_rows.user
    ) AND (
      (
        fct_visits_rows.metric_time__month <= fct_buys_rows.metric_time__month
      ) AND (
        fct_visits_rows.metric_time__month > DATE_SUB(CAST(fct_buys_rows.metric_time__month AS DATETIME), INTERVAL 1 month)
      )
    )
)

, overall_fct_buys_with_fct_visits AS (
  -- Find conversions for user within the range of 1 month
  SELECT
    SUM(__buys_month) AS __buys_month
  FROM fct_buys_with_fct_visits
)

SELECT
  CAST(MAX(overall_fct_buys_with_fct_visits.__buys_month) AS FLOAT64) / CAST(NULLIF(MAX(overall_visits.__visits), 0) AS FLOAT64) AS visit_buy_conversion_rate_with_monthly_conversion
FROM overall_visits
CROSS JOIN
  overall_fct_buys_with_fct_visits

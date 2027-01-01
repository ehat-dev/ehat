test_name: test_conversion_metric_with_window
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric with a window.
sql_engine: BigQuery
---
WITH visits_by_day AS (
  -- Read Elements From Semantic Model 'visits_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , SUM(1) AS __visits
  FROM ***************************.fct_visits
  WHERE TIMESTAMP_TRUNC(ds, day) = '2020-01-01'
  GROUP BY
    metric_time__day
)

, fct_visits_rows AS (
  -- Read Elements From Semantic Model 'visits_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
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
  INNER JOIN (
    -- Read Elements From Semantic Model 'buys_source'
    -- Metric Time Dimension 'ds'
    -- Add column with generated UUID
    SELECT
      TIMESTAMP_TRUNC(ds, day) AS metric_time__day
      , user_id AS user
      , 1 AS __buys
      , GENERATE_UUID() AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      fct_visits_rows.user = fct_buys_rows.user
    ) AND (
      (
        fct_visits_rows.metric_time__day <= fct_buys_rows.metric_time__day
      ) AND (
        fct_visits_rows.metric_time__day > DATE_SUB(CAST(fct_buys_rows.metric_time__day AS DATETIME), INTERVAL 7 day)
      )
    )
)

, fct_buys_with_fct_visits_by_day AS (
  -- Find conversions for user within the range of 7 day
  SELECT
    metric_time__day
    , SUM(__buys) AS __buys
  FROM fct_buys_with_fct_visits
  WHERE metric_time__day = '2020-01-01'
  GROUP BY
    metric_time__day
)

, visits_and_more_by_day AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(visits_by_day.metric_time__day, fct_buys_with_fct_visits_by_day.metric_time__day) AS metric_time__day
    , MAX(visits_by_day.__visits) AS __visits
    , MAX(fct_buys_with_fct_visits_by_day.__buys) AS __buys
  FROM visits_by_day
  FULL OUTER JOIN
    fct_buys_with_fct_visits_by_day
  ON
    visits_by_day.metric_time__day = fct_buys_with_fct_visits_by_day.metric_time__day
  GROUP BY
    metric_time__day
)

SELECT
  metric_time__day
  , CAST(__buys AS FLOAT64) / CAST(NULLIF(__visits, 0) AS FLOAT64) AS visit_buy_conversion_rate_7days
FROM visits_and_more_by_day

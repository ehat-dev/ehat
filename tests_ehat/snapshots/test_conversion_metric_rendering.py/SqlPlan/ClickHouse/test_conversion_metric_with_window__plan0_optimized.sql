test_name: test_conversion_metric_with_window
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric with a window.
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
    , metric_time__day
  FROM fct_visits_rows_2
  WHERE metric_time__day = '2020-01-01'
)

, visits_by_day AS (
  SELECT
    metric_time__day
    , SUM(__visits) AS __visits
  FROM filtered_fct_visits
  GROUP BY
    metric_time__day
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
  INNER JOIN (
    SELECT
      toStartOfDay(ds) AS metric_time__day
      , user_id AS user
      , 1 AS __buys
      , generateUUIDv4() AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      fct_visits_rows.user = fct_buys_rows.user
    ) AND (
      (
        fct_visits_rows.metric_time__day <= fct_buys_rows.metric_time__day
      ) AND (
        fct_visits_rows.metric_time__day > addDays(fct_buys_rows.metric_time__day, -7)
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
    , metric_time__day
  FROM fct_buys_rows_2
  WHERE metric_time__day = '2020-01-01'
)

, buys_by_day AS (
  SELECT
    metric_time__day
    , SUM(__buys) AS __buys
  FROM filtered_fct_buys
  GROUP BY
    metric_time__day
)

, visits_and_buys_by_day AS (
  SELECT
    COALESCE(visits_by_day.metric_time__day, buys_by_day.metric_time__day) AS metric_time__day
    , MAX(visits_by_day.__visits) AS __visits
    , MAX(buys_by_day.__buys) AS __buys
  FROM visits_by_day
  FULL OUTER JOIN
    buys_by_day
  ON
    visits_by_day.metric_time__day = buys_by_day.metric_time__day
  GROUP BY
    COALESCE(visits_by_day.metric_time__day, buys_by_day.metric_time__day)
)

SELECT
  metric_time__day
  , CAST(__buys AS Nullable(Float64)) / CAST(NULLIF(__visits, 0) AS Nullable(Float64)) AS visit_buy_conversion_rate_7days
FROM visits_and_buys_by_day
SETTINGS join_use_nulls = 1

test_name: test_conversion_metric_with_base_measure_filter
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric with a filter defined on its base_measure input.

  A filter attached at the point a metric's base input is declared (`base_measure`/`base_metric`) is distinct
  from that input's own definition-level filter, and previously was silently dropped during dataflow plan
  construction.
sql_engine: ClickHouse
---
WITH fct_visits_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , user_id AS user
    , referrer_id AS visit__referrer_id
    , 1 AS __visits
  FROM ***************************.fct_visits
)

, visits_by_day AS (
  SELECT
    metric_time__day
    , SUM(__visits) AS __visits
  FROM fct_visits_rows
  WHERE visit__referrer_id = 'ref_id_01'
  GROUP BY
    metric_time__day
)

, filtered_fct_visits AS (
  SELECT
    metric_time__day
    , fct_visits_rows.user
    , visit__referrer_id
  FROM fct_visits_rows
  WHERE visit__referrer_id = 'ref_id_01'
)

, fct_visits_with_fct_buys AS (
  SELECT
    filtered_fct_visits.metric_time__day AS metric_time__day
    , fct_buys_rows.__buys AS __buys
    , ROW_NUMBER() OVER (
      PARTITION BY fct_buys_rows.mf_internal_uuid
      ORDER BY
        filtered_fct_visits.metric_time__day DESC
        , filtered_fct_visits.visit__referrer_id
    ) AS mf_internal_uuid__row_number
  FROM filtered_fct_visits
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
      filtered_fct_visits.user = fct_buys_rows.user
    ) AND (
      (
        filtered_fct_visits.metric_time__day <= fct_buys_rows.metric_time__day
      ) AND (
        filtered_fct_visits.metric_time__day > addDays(fct_buys_rows.metric_time__day, -7)
      )
    )
)

, buys_by_day AS (
  SELECT
    metric_time__day
    , SUM(__buys) AS __buys
  FROM fct_visits_with_fct_buys
  WHERE mf_internal_uuid__row_number = 1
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
  , CAST(__buys AS Nullable(Float64)) / CAST(NULLIF(__visits, 0) AS Nullable(Float64)) AS visit_buy_conversion_rate_with_base_measure_filter
FROM visits_and_buys_by_day
SETTINGS join_use_nulls = 1

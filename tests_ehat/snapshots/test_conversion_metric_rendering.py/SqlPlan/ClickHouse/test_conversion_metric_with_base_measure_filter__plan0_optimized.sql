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

, fct_visits_rows_2 AS (
  SELECT
    metric_time__day
    , visit__referrer_id
    , __visits AS visits
  FROM fct_visits_rows
)

, filtered_fct_visits AS (
  SELECT
    visits AS __visits
    , metric_time__day
  FROM fct_visits_rows_2
  WHERE visit__referrer_id = 'ref_id_01'
)

, visits_by_day AS (
  SELECT
    metric_time__day
    , SUM(__visits) AS __visits
  FROM filtered_fct_visits
  GROUP BY
    metric_time__day
)

, fct_visits_rows_3 AS (
  SELECT
    metric_time__day
    , fct_visits_rows.user
    , visit__referrer_id
    , __visits AS visits
  FROM fct_visits_rows
)

, filtered_fct_visits_2 AS (
  SELECT
    visits AS __visits
    , visit__referrer_id
    , metric_time__day
    , fct_visits_rows_3.user
  FROM fct_visits_rows_3
  WHERE visit__referrer_id = 'ref_id_01'
)

, fct_buys_with_fct_visits AS (
  SELECT DISTINCT
    FIRST_VALUE(filtered_fct_visits_2.__visits) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        filtered_fct_visits_2.metric_time__day DESC
        , filtered_fct_visits_2.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS __visits
    , FIRST_VALUE(filtered_fct_visits_2.visit__referrer_id) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        filtered_fct_visits_2.metric_time__day DESC
        , filtered_fct_visits_2.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS visit__referrer_id
    , FIRST_VALUE(filtered_fct_visits_2.metric_time__day) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        filtered_fct_visits_2.metric_time__day DESC
        , filtered_fct_visits_2.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__day
    , FIRST_VALUE(filtered_fct_visits_2.user) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        filtered_fct_visits_2.metric_time__day DESC
        , filtered_fct_visits_2.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS user
    , fct_buys_rows.mf_internal_uuid AS mf_internal_uuid
    , fct_buys_rows.__buys AS __buys
  FROM filtered_fct_visits_2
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
      filtered_fct_visits_2.user = fct_buys_rows.user
    ) AND (
      (
        filtered_fct_visits_2.metric_time__day <= fct_buys_rows.metric_time__day
      ) AND (
        filtered_fct_visits_2.metric_time__day > addDays(fct_buys_rows.metric_time__day, -7)
      )
    )
)

, fct_buys_with_fct_visits_by_day AS (
  SELECT
    metric_time__day
    , SUM(__buys) AS __buys
  FROM fct_buys_with_fct_visits
  GROUP BY
    metric_time__day
)

, visits_and_more_by_day AS (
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
    COALESCE(visits_by_day.metric_time__day, fct_buys_with_fct_visits_by_day.metric_time__day)
)

SELECT
  metric_time__day
  , CAST(__buys AS Nullable(Float64)) / CAST(NULLIF(__visits, 0) AS Nullable(Float64)) AS visit_buy_conversion_rate_with_base_measure_filter
FROM visits_and_more_by_day
SETTINGS join_use_nulls = 1

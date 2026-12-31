test_name: test_conversion_metric_with_filter_not_in_group_by
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric.
sql_engine: BigQuery
---
WITH fct_visits_rows AS (
  -- Read Elements From Semantic Model 'visits_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , user_id AS user
    , referrer_id AS visit__referrer_id
    , 1 AS __visits
  FROM ***************************.fct_visits
)

, fct_buys_rows AS (
  -- Read Elements From Semantic Model 'buys_source'
  -- Metric Time Dimension 'ds'
  -- Add column with generated UUID
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , user_id AS user
    , 1 AS __buys_fill_nulls_with_0
    , GENERATE_UUID() AS mf_internal_uuid
  FROM ***************************.fct_buys
)

, fct_buys_with_fct_visits AS (
  -- Dedupe the fanout with mf_internal_uuid in the conversion data set
  SELECT DISTINCT
    FIRST_VALUE(fct_visits_rows.__visits) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        fct_visits_rows.metric_time__day DESC
        , fct_visits_rows.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS __visits
    , FIRST_VALUE(fct_visits_rows.visit__referrer_id) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        fct_visits_rows.metric_time__day DESC
        , fct_visits_rows.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS visit__referrer_id
    , FIRST_VALUE(fct_visits_rows.metric_time__day) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        fct_visits_rows.metric_time__day DESC
        , fct_visits_rows.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__day
    , FIRST_VALUE(fct_visits_rows.user) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        fct_visits_rows.metric_time__day DESC
        , fct_visits_rows.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS user
    , fct_buys_rows.mf_internal_uuid AS mf_internal_uuid
    , fct_buys_rows.__buys_fill_nulls_with_0 AS __buys_fill_nulls_with_0
  FROM fct_visits_rows
  INNER JOIN
    fct_buys_rows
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

, fct_buys_rows_2 AS (
  -- Find conversions for user within the range of 7 day
  SELECT
    visit__referrer_id
    , __buys_fill_nulls_with_0 AS buys_fill_nulls_with_0
  FROM fct_buys_with_fct_visits
)

, overall_buys_fill_nulls_with_0 AS (
  SELECT
    SUM(buys_fill_nulls_with_0) AS __buys_fill_nulls_with_0
  FROM fct_buys_rows_2
  WHERE visit__referrer_id = 'ref_id_01'
)

SELECT
  COALESCE(__buys_fill_nulls_with_0, 0) AS visit_buy_conversions
FROM overall_buys_fill_nulls_with_0

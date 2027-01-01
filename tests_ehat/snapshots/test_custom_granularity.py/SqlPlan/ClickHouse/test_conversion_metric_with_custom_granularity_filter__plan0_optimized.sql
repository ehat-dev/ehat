test_name: test_conversion_metric_with_custom_granularity_filter
test_filename: test_custom_granularity.py
sql_engine: ClickHouse
---
WITH fct_visits_rows AS (
  SELECT
    1 AS __visits
    , toStartOfDay(ds) AS ds__day
    , user_id AS user
  FROM ***************************.fct_visits
)

, fct_visits_with_mf_time_spine AS (
  SELECT
    fct_visits_rows.ds__day AS metric_time__day
    , fct_visits_rows.user AS user
    , fct_visits_rows.__visits AS __visits
    , mf_time_spine.alien_day AS metric_time__alien_day
  FROM fct_visits_rows
  LEFT OUTER JOIN
    ***************************.mf_time_spine
  ON
    fct_visits_rows.ds__day = mf_time_spine.ds
)

, fct_visits_rows_2 AS (
  SELECT
    metric_time__alien_day
    , __visits AS visits
  FROM fct_visits_with_mf_time_spine
)

, filtered_fct_visits AS (
  SELECT
    visits AS __visits
    , metric_time__alien_day
  FROM fct_visits_rows_2
  WHERE metric_time__alien_day = '2020-01-01'
)

, visits_by_alien_day AS (
  SELECT
    metric_time__alien_day
    , SUM(__visits) AS __visits
  FROM filtered_fct_visits
  GROUP BY
    metric_time__alien_day
)

, fct_buys_with_fct_visits AS (
  SELECT DISTINCT
    FIRST_VALUE(fct_visits_with_mf_time_spine.__visits) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_with_mf_time_spine.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS __visits
    , FIRST_VALUE(fct_visits_with_mf_time_spine.metric_time__alien_day) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_with_mf_time_spine.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__alien_day
    , FIRST_VALUE(fct_visits_with_mf_time_spine.metric_time__day) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_with_mf_time_spine.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__day
    , FIRST_VALUE(fct_visits_with_mf_time_spine.user) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_with_mf_time_spine.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS user
    , fct_buys_rows.mf_internal_uuid AS mf_internal_uuid
    , fct_buys_rows.__buys AS __buys
  FROM fct_visits_with_mf_time_spine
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
      fct_visits_with_mf_time_spine.user = fct_buys_rows.user
    ) AND (
      (
        fct_visits_with_mf_time_spine.metric_time__day <= fct_buys_rows.metric_time__day
      ) AND (
        fct_visits_with_mf_time_spine.metric_time__day > addDays(fct_buys_rows.metric_time__day, -7)
      )
    )
)

, fct_buys_rows_2 AS (
  SELECT
    metric_time__alien_day
    , __buys AS buys
  FROM fct_buys_with_fct_visits
)

, filtered_fct_buys AS (
  SELECT
    buys AS __buys
    , metric_time__alien_day
  FROM fct_buys_rows_2
  WHERE metric_time__alien_day = '2020-01-01'
)

, buys_by_alien_day AS (
  SELECT
    metric_time__alien_day
    , SUM(__buys) AS __buys
  FROM filtered_fct_buys
  GROUP BY
    metric_time__alien_day
)

, visits_and_buys_by_alien_day AS (
  SELECT
    COALESCE(visits_by_alien_day.metric_time__alien_day, buys_by_alien_day.metric_time__alien_day) AS metric_time__alien_day
    , MAX(visits_by_alien_day.__visits) AS __visits
    , MAX(buys_by_alien_day.__buys) AS __buys
  FROM visits_by_alien_day
  FULL OUTER JOIN
    buys_by_alien_day
  ON
    visits_by_alien_day.metric_time__alien_day = buys_by_alien_day.metric_time__alien_day
  GROUP BY
    COALESCE(visits_by_alien_day.metric_time__alien_day, buys_by_alien_day.metric_time__alien_day)
)

SELECT
  metric_time__alien_day
  , CAST(__buys AS Nullable(Float64)) / CAST(NULLIF(__visits, 0) AS Nullable(Float64)) AS visit_buy_conversion_rate_7days
FROM visits_and_buys_by_alien_day
SETTINGS join_use_nulls = 1

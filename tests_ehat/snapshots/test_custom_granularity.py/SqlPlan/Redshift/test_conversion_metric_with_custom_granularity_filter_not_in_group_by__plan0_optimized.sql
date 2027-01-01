test_name: test_conversion_metric_with_custom_granularity_filter_not_in_group_by
test_filename: test_custom_granularity.py
sql_engine: Redshift
---
WITH fct_visits_rows AS (
  -- Read Elements From Semantic Model 'visits_source'
  SELECT
    1 AS __visits
    , DATE_TRUNC('day', ds) AS ds__day
    , user_id AS "user"
  FROM ***************************.fct_visits
)

, fct_visits_with_mf_time_spine AS (
  -- Metric Time Dimension 'ds'
  -- Join to Custom Granularity Dataset
  SELECT
    fct_visits_rows.ds__day AS metric_time__day
    , fct_visits_rows."user" AS "user"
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

, overall_visits AS (
  SELECT
    SUM(visits) AS __visits
  FROM fct_visits_rows_2
  WHERE metric_time__alien_day = '2020-01-01'
)

, fct_buys_with_fct_visits AS (
  -- Dedupe the fanout with mf_internal_uuid in the conversion data set
  SELECT DISTINCT
    FIRST_VALUE(fct_visits_with_mf_time_spine.__visits) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_with_mf_time_spine.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS __visits
    , FIRST_VALUE(fct_visits_with_mf_time_spine.metric_time__alien_day) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_with_mf_time_spine.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__alien_day
    , FIRST_VALUE(fct_visits_with_mf_time_spine.metric_time__day) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_with_mf_time_spine.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__day
    , FIRST_VALUE(fct_visits_with_mf_time_spine."user") OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_with_mf_time_spine.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS "user"
    , fct_buys_rows.mf_internal_uuid AS mf_internal_uuid
    , fct_buys_rows.__buys AS __buys
  FROM fct_visits_with_mf_time_spine
  INNER JOIN (
    -- Read Elements From Semantic Model 'buys_source'
    -- Metric Time Dimension 'ds'
    -- Add column with generated UUID
    SELECT
      DATE_TRUNC('day', ds) AS metric_time__day
      , user_id AS "user"
      , 1 AS __buys
      , CONCAT(CAST(RANDOM()*100000000 AS INT)::VARCHAR,CAST(RANDOM()*100000000 AS INT)::VARCHAR) AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      fct_visits_with_mf_time_spine."user" = fct_buys_rows."user"
    ) AND (
      (
        fct_visits_with_mf_time_spine.metric_time__day <= fct_buys_rows.metric_time__day
      ) AND (
        fct_visits_with_mf_time_spine.metric_time__day > DATEADD(day, -7, fct_buys_rows.metric_time__day)
      )
    )
)

, fct_buys_rows_2 AS (
  -- Find conversions for user within the range of 7 day
  SELECT
    metric_time__alien_day
    , __buys AS buys
  FROM fct_buys_with_fct_visits
)

, overall_buys AS (
  SELECT
    SUM(buys) AS __buys
  FROM fct_buys_rows_2
  WHERE metric_time__alien_day = '2020-01-01'
)

SELECT
  CAST(MAX(overall_buys.__buys) AS DOUBLE PRECISION) / CAST(NULLIF(MAX(overall_visits.__visits), 0) AS DOUBLE PRECISION) AS visit_buy_conversion_rate_7days
FROM overall_visits
CROSS JOIN
  overall_buys

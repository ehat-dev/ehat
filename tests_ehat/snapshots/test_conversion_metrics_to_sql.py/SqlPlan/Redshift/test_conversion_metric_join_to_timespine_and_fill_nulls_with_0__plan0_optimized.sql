test_name: test_conversion_metric_join_to_timespine_and_fill_nulls_with_0
test_filename: test_conversion_metrics_to_sql.py
docstring:
  Test conversion metric that joins to time spine and fills nulls with 0.
sql_engine: Redshift
---
WITH fct_visits_rows AS (
  -- Read Elements From Semantic Model 'visits_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , user_id AS "user"
    , 1 AS __visits_fill_nulls_with_0_join_to_timespine
  FROM ***************************.fct_visits
)

, mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS ds__day
  FROM ***************************.mf_time_spine
)

, visits_fill_nulls_with_0_join_to_timespine_by_day AS (
  SELECT
    metric_time__day
    , SUM(__visits_fill_nulls_with_0_join_to_timespine) AS __visits_fill_nulls_with_0_join_to_timespine
  FROM fct_visits_rows
  GROUP BY
    metric_time__day
)

, visits_fill_nulls_with_0_join_to_timespine_by_day_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.ds__day AS metric_time__day
    , visits_fill_nulls_with_0_join_to_timespine_by_day.__visits_fill_nulls_with_0_join_to_timespine AS __visits_fill_nulls_with_0_join_to_timespine
  FROM mf_time_spine_rows
  LEFT OUTER JOIN
    visits_fill_nulls_with_0_join_to_timespine_by_day
  ON
    mf_time_spine_rows.ds__day = visits_fill_nulls_with_0_join_to_timespine_by_day.metric_time__day
)

, fct_buys_with_fct_visits AS (
  -- Dedupe the fanout with mf_internal_uuid in the conversion data set
  SELECT DISTINCT
    FIRST_VALUE(fct_visits_rows.__visits_fill_nulls_with_0_join_to_timespine) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS __visits_fill_nulls_with_0_join_to_timespine
    , FIRST_VALUE(fct_visits_rows.metric_time__day) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__day
    , FIRST_VALUE(fct_visits_rows."user") OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS "user"
    , fct_buys_rows.mf_internal_uuid AS mf_internal_uuid
    , fct_buys_rows.__buys_null_filled AS __buys_null_filled
  FROM fct_visits_rows
  INNER JOIN (
    -- Read Elements From Semantic Model 'buys_source'
    -- Metric Time Dimension 'ds'
    -- Add column with generated UUID
    SELECT
      DATE_TRUNC('day', ds) AS metric_time__day
      , user_id AS "user"
      , 1 AS __buys_null_filled
      , CONCAT(CAST(RANDOM()*100000000 AS INT)::VARCHAR,CAST(RANDOM()*100000000 AS INT)::VARCHAR) AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      fct_visits_rows."user" = fct_buys_rows."user"
    ) AND (
      (
        fct_visits_rows.metric_time__day <= fct_buys_rows.metric_time__day
      ) AND (
        fct_visits_rows.metric_time__day > DATEADD(day, -7, fct_buys_rows.metric_time__day)
      )
    )
)

, fct_buys_with_fct_visits_by_day AS (
  -- Find conversions for user within the range of 7 day
  SELECT
    metric_time__day
    , SUM(__buys_null_filled) AS __buys_null_filled
  FROM fct_buys_with_fct_visits
  GROUP BY
    metric_time__day
)

, buys_null_filled_by_day AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.ds__day AS metric_time__day
    , fct_buys_with_fct_visits_by_day.__buys_null_filled AS __buys_null_filled
  FROM mf_time_spine_rows
  LEFT OUTER JOIN
    fct_buys_with_fct_visits_by_day
  ON
    mf_time_spine_rows.ds__day = fct_buys_with_fct_visits_by_day.metric_time__day
)

, visits_fill_nulls_with_0_join_to_timespine_and_more_by_day AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(visits_fill_nulls_with_0_join_to_timespine_by_day_2.metric_time__day, buys_null_filled_by_day.metric_time__day) AS metric_time__day
    , COALESCE(MAX(visits_fill_nulls_with_0_join_to_timespine_by_day_2.__visits_fill_nulls_with_0_join_to_timespine), 0) AS __visits_fill_nulls_with_0_join_to_timespine
    , COALESCE(MAX(buys_null_filled_by_day.__buys_null_filled), 0) AS __buys_null_filled
  FROM visits_fill_nulls_with_0_join_to_timespine_by_day_2
  FULL OUTER JOIN
    buys_null_filled_by_day
  ON
    visits_fill_nulls_with_0_join_to_timespine_by_day_2.metric_time__day = buys_null_filled_by_day.metric_time__day
  GROUP BY
    COALESCE(visits_fill_nulls_with_0_join_to_timespine_by_day_2.metric_time__day, buys_null_filled_by_day.metric_time__day)
)

SELECT
  metric_time__day
  , CAST(__buys_null_filled AS DOUBLE PRECISION) / CAST(NULLIF(__visits_fill_nulls_with_0_join_to_timespine, 0) AS DOUBLE PRECISION) AS visit_buy_conversion_rate_7days_fill_nulls_with_0
FROM visits_fill_nulls_with_0_join_to_timespine_and_more_by_day

test_name: test_offset_by_custom_granularity_node
test_filename: test_dataflow_to_sql_plan.py
sql_engine: DuckDB
---
WITH mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  -- Get Custom Granularity Bounds
  SELECT
    ds AS ds__day
    , alien_day AS ds__alien_day
    , FIRST_VALUE(ds) OVER (
      PARTITION BY alien_day
      ORDER BY ds
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS ds__alien_day__first_value
    , LAST_VALUE(ds) OVER (
      PARTITION BY alien_day
      ORDER BY ds
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS ds__alien_day__last_value
    , ROW_NUMBER() OVER (
      PARTITION BY alien_day
      ORDER BY ds
    ) AS ds__day__row_number
  FROM ***************************.mf_time_spine
)

, distinct_alien_day_first_value_and_last_value AS (
  -- Get Unique Rows for Custom Granularity Bounds
  SELECT
    ds__alien_day
    , ds__alien_day__first_value
    , ds__alien_day__last_value
  FROM mf_time_spine_rows
  GROUP BY
    ds__alien_day
    , ds__alien_day__first_value
    , ds__alien_day__last_value
)

, distinct_alien_day_and_lead AS (
  -- Offset Custom Granularity Bounds
  SELECT
    ds__alien_day
    , LEAD(ds__alien_day__first_value, 3) OVER (ORDER BY ds__alien_day__first_value) AS ds__alien_day__first_value__lead
    , LEAD(ds__alien_day__last_value, 3) OVER (ORDER BY ds__alien_day__first_value) AS ds__alien_day__last_value__lead
  FROM distinct_alien_day_first_value_and_last_value
)

, mf_time_spine_with_distinct_alien_day_and_lead AS (
  -- Offset Base Granularity By Custom Granularity Period(s)
  SELECT
    mf_time_spine_rows.ds__day AS ds__day
    , CASE
      WHEN (distinct_alien_day_and_lead.ds__alien_day__first_value__lead + INTERVAL (mf_time_spine_rows.ds__day__row_number - 1) day) <= distinct_alien_day_and_lead.ds__alien_day__last_value__lead
        THEN distinct_alien_day_and_lead.ds__alien_day__first_value__lead + INTERVAL (mf_time_spine_rows.ds__day__row_number - 1) day
      ELSE NULL
    END AS ds__day__lead
  FROM mf_time_spine_rows
  INNER JOIN
    distinct_alien_day_and_lead
  ON
    mf_time_spine_rows.ds__alien_day = distinct_alien_day_and_lead.ds__alien_day
  WHERE ds__alien_day__first_value__lead IS NOT NULL
)

SELECT
  ds__day
  , DATE_TRUNC('month', ds__day__lead) AS metric_time__month
FROM mf_time_spine_with_distinct_alien_day_and_lead

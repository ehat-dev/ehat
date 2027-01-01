test_name: test_custom_offset_window_with_granularity_and_date_part
test_filename: test_custom_granularity.py
sql_engine: Postgres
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
    , LEAD(ds__alien_day__first_value, 1) OVER (ORDER BY ds__alien_day__first_value) AS ds__alien_day__first_value__lead
    , LEAD(ds__alien_day__last_value, 1) OVER (ORDER BY ds__alien_day__first_value) AS ds__alien_day__last_value__lead
  FROM distinct_alien_day_first_value_and_last_value
)

, mf_time_spine_with_distinct_alien_day_and_lead AS (
  -- Offset Base Granularity By Custom Granularity Period(s)
  SELECT
    mf_time_spine_rows.ds__day AS ds__day
    , CASE
      WHEN (distinct_alien_day_and_lead.ds__alien_day__first_value__lead + MAKE_INTERVAL(days => CAST ((mf_time_spine_rows.ds__day__row_number - 1) AS INTEGER))) <= distinct_alien_day_and_lead.ds__alien_day__last_value__lead
        THEN distinct_alien_day_and_lead.ds__alien_day__first_value__lead + MAKE_INTERVAL(days => CAST ((mf_time_spine_rows.ds__day__row_number - 1) AS INTEGER))
      ELSE NULL
    END AS ds__day__lead
  FROM mf_time_spine_rows
  INNER JOIN
    distinct_alien_day_and_lead
  ON
    mf_time_spine_rows.ds__alien_day = distinct_alien_day_and_lead.ds__alien_day
  WHERE ds__alien_day__first_value__lead IS NOT NULL
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_by_alien_day_month_and_extract_year AS (
  -- Join to Time Spine Dataset
  -- Join to Custom Granularity Dataset
  SELECT
    mf_time_spine.alien_day AS metric_time__alien_day
    , DATE_TRUNC('month', mf_time_spine_with_distinct_alien_day_and_lead.ds__day__lead) AS booking__ds__month
    , EXTRACT(year FROM mf_time_spine_with_distinct_alien_day_and_lead.ds__day__lead) AS metric_time__extract_year
    , SUM(fct_bookings_rows.__bookings) AS bookings
  FROM mf_time_spine_with_distinct_alien_day_and_lead
  INNER JOIN
    fct_bookings_rows
  ON
    mf_time_spine_with_distinct_alien_day_and_lead.ds__day = fct_bookings_rows.metric_time__day
  LEFT OUTER JOIN
    ***************************.mf_time_spine
  ON
    mf_time_spine_with_distinct_alien_day_and_lead.ds__day__lead = mf_time_spine.ds
  GROUP BY
    mf_time_spine.alien_day
    , DATE_TRUNC('month', mf_time_spine_with_distinct_alien_day_and_lead.ds__day__lead)
    , EXTRACT(year FROM mf_time_spine_with_distinct_alien_day_and_lead.ds__day__lead)
)

SELECT
  metric_time__alien_day
  , booking__ds__month
  , metric_time__extract_year
  , bookings AS bookings_offset_one_alien_day
FROM bookings_by_alien_day_month_and_extract_year

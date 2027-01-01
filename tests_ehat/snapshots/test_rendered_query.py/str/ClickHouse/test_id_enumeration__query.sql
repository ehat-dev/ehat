test_name: test_id_enumeration
test_filename: test_rendered_query.py
sql_engine: ClickHouse
---
SELECT
  COALESCE(subq_5.metric_time__day, subq_11.metric_time__day) AS metric_time__day
  , MAX(subq_5.bookings) AS bookings
  , MAX(subq_11.listings) AS listings
FROM (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , SUM(1) AS bookings
  FROM ***************************.fct_bookings bookings_source_src_10000
  GROUP BY
    toStartOfDay(ds)
) subq_5
FULL OUTER JOIN (
  SELECT
    toStartOfDay(created_at) AS metric_time__day
    , SUM(1) AS listings
  FROM ***************************.dim_listings_latest listings_latest_src_10000
  GROUP BY
    toStartOfDay(created_at)
) subq_11
ON
  subq_5.metric_time__day = subq_11.metric_time__day
GROUP BY
  COALESCE(subq_5.metric_time__day, subq_11.metric_time__day)
SETTINGS join_use_nulls = 1

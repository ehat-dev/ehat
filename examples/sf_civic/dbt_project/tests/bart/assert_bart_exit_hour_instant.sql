-- Fails if exit_hour_ts does not read back as exit_date and exit_hour on a San Francisco clock. A row in the hour that
-- the spring DST change skips would fail here.
select exit_date, exit_hour, exit_hour_ts
from (
    select exit_date, exit_hour, exit_hour_ts from {{ ref('fct_bart_od_hourly') }}
    union all
    select exit_date, exit_hour, exit_hour_ts from {{ ref('fct_bart_station_hourly') }}
) t
where exit_hour_ts is null
   or {{ sf_local_date('exit_hour_ts') }} <> exit_date
   or {{ bart_local_hour('exit_hour_ts') }} <> exit_hour

-- Fails if the service day does not follow from the exit hour. It cannot tell whether the fetcher moved the publisher's
-- hours 24-26 to the next date, because the raw table no longer holds the file date and hour.
select exit_date, exit_hour, service_date
from (
    select exit_date, exit_hour, service_date from {{ ref('fct_bart_od_hourly') }}
    union all
    select exit_date, exit_hour, service_date from {{ ref('fct_bart_station_hourly') }}
) t
where exit_hour not between 0 and 23
   or service_date <> case when exit_hour <= 2 then {{ add_days('exit_date', -1) }} else exit_date end

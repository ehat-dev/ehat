-- Fails if the pairs of a station-hour hold more trips than its exit or entry total, or the total is missing. Both facts
-- are built from the same files, and every preset loads the totals of all stations its pairs use.
with pairs as (
    select exit_date, exit_hour, destination_station as station_code, sum(trip_count) as exits, 0 as entries
    from {{ ref('fct_bart_od_hourly') }}
    group by 1, 2, 3
    union all
    select exit_date, exit_hour, origin_station as station_code, 0 as exits, sum(trip_count) as entries
    from {{ ref('fct_bart_od_hourly') }}
    group by 1, 2, 3
)
select p.exit_date, p.exit_hour, p.station_code
from pairs p
left join {{ ref('fct_bart_station_hourly') }} s
    on p.exit_date = s.exit_date and p.exit_hour = s.exit_hour and p.station_code = s.station_code
where s.station_code is null
   or p.exits > s.exits
   or p.entries > s.entries

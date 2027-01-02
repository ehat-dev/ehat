-- Fails if legacy_mart_bart_station_daily differs from a recomputation from fct_bart_station_hourly at any key.
with expected as (
    select
        exit_date,
        station_code,
        coalesce(sum(entries), 0) as expected_entries,
        coalesce(sum(exits), 0) as expected_exits,
        coalesce(sum(exits - entries), 0) as expected_net_exits,
        coalesce(sum(case when {{ bart_iso_weekday('service_date') }} <= 5 and exit_hour in (7, 8, 9) then exits else 0 end), 0) as expected_am_peak_exits,
        coalesce(sum(case when {{ bart_iso_weekday('service_date') }} <= 5 and exit_hour in (16, 17, 18) then entries else 0 end), 0) as expected_pm_peak_entries,
        coalesce(sum(case when {{ bart_iso_weekday('service_date') }} >= 6 then exits else 0 end), 0) as expected_weekend_exits,
        count(*) as expected_active_hours
    from {{ ref('fct_bart_station_hourly') }}
    group by 1, 2
)
select e.exit_date, e.station_code
from expected e
left join {{ ref('legacy_mart_bart_station_daily') }} m
    on e.exit_date = m.exit_date and e.station_code = m.station_code
where m.station_code is null
   or m.entries <> e.expected_entries or m.exits <> e.expected_exits or m.net_exits <> e.expected_net_exits
   or m.am_peak_exits <> e.expected_am_peak_exits or m.pm_peak_entries <> e.expected_pm_peak_entries
   or m.weekend_exits <> e.expected_weekend_exits or m.active_hours <> e.expected_active_hours
union all
select m.exit_date, m.station_code
from {{ ref('legacy_mart_bart_station_daily') }} m
left join expected e
    on e.exit_date = m.exit_date and e.station_code = m.station_code
where e.station_code is null
union all
select exit_date, station_code
from {{ ref('legacy_mart_bart_station_daily') }}
group by 1, 2
having count(*) > 1

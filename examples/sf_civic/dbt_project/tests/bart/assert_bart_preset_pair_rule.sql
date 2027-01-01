-- Fails if a loaded pair or station lies outside the preset_rule of its source, or the preset is unknown. It does not
-- count stations: one without trips in a short window has no rows. Missing stations show in
-- assert_bart_od_within_station_totals and assert_bart_system_entries_equal_exits.
with loaded as (
    select {{ bart_base_preset('preset') }} as base_preset from sf_civic_raw._sf_civic_preset_meta
),
pair_rows as (
    select
        t.od_hour_id as row_id,
        l.base_preset as base_preset,
        o.is_sf_station as o_sf,
        d.is_sf_station as d_sf,
        o.is_downtown_station as o_downtown,
        d.is_downtown_station as d_downtown,
        t.origin_station as origin_station,
        t.destination_station as destination_station
    from {{ ref('fct_bart_od_hourly') }} t
    cross join loaded l
    left join {{ ref('dim_bart_stations') }} o on t.origin_station = o.station_code
    left join {{ ref('dim_bart_stations') }} d on t.destination_station = d.station_code
),
station_rows as (
    select f.station_hour_id as row_id, l.base_preset as base_preset, s.is_sf_station as is_sf
    from {{ ref('fct_bart_station_hourly') }} f
    cross join loaded l
    left join {{ ref('dim_bart_stations') }} s on f.station_code = s.station_code
)
select row_id
from pair_rows
where base_preset not in ('dev', 'recent', 'medium', 'full', 'full_through_2026')
   or (o_sf = 0 and d_sf = 0)
   or (o_sf = 0 and origin_station not in ('SFIA', '12TH'))
   or (d_sf = 0 and destination_station not in ('SFIA', '12TH'))
   or (base_preset in ('dev', 'recent', 'medium') and (o_sf = 0 or d_sf = 0))
   or (base_preset in ('dev', 'recent') and o_downtown = d_downtown)
union all
select row_id
from station_rows
where base_preset not in ('dev', 'recent', 'medium', 'full', 'full_through_2026')
   or (base_preset in ('dev', 'recent') and is_sf = 0)

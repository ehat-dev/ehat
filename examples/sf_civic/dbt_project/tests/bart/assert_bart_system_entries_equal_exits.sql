-- Every trip has one entry and one exit in the same exit hour, so the two totals differ if a station is missing. Applies
-- to the presets that load every station; dev and recent hold only the San Francisco ones.
select f.exit_date, f.exit_hour
from {{ ref('fct_bart_station_hourly') }} f
cross join (select {{ bart_base_preset('preset') }} as base_preset from sf_civic_raw._sf_civic_preset_meta) p
where p.base_preset in ('medium', 'full', 'full_through_2026')
group by f.exit_date, f.exit_hour
having sum(f.entries) <> sum(f.exits)

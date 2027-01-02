-- Holds the preset_where rule: rolls inside 2021-2025, and sampled presets keep only their lot digits.
select f.roll_row_id
from {{ ref('fct_property_tax_rolls') }} f
cross join (select min(preset) as preset from sf_civic_raw._sf_civic_preset_meta) m
where f.closed_roll_year < 2021
   or f.closed_roll_year > 2025
   or (m.preset in ('dev', 'recent') and (f.closed_roll_year < 2024 or substr(f.lot, 3, 1) <> '6'))
   or (m.preset = 'medium' and (f.closed_roll_year < 2023 or substr(f.lot, 3, 1) not in ('3', '6')))

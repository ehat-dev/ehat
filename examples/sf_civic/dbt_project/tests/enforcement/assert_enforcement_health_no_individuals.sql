-- Only a permit type that names a fixed place may carry a location. Code and name must both match, so a type that reuses
-- a code fails here. The codes are those of the select expressions in sources_manifest.yml.
{% set places = [
    ('MKTS', ['H03', 'H04', 'H05', 'H06', 'H07', 'H08', 'H09']),
    ('MARKETS', ['H14', 'H15', 'H18', 'H21', 'H80', 'H81', 'H83']),
    ('RESTAURANT', ['H24', 'H25', 'H26']),
    ('TAKE-OUTS', ['H28']),
    ('FAST FOOD', ['H29']),
    ('CATERING FACILIT', ['H30', 'J07']),
    ('COMMISSAR', ['H33', 'J08']),
    ('STADIUM', ['H36']),
    ('HOSPITAL', ['H40', 'H43']),
    ('PET SHOP', ['H42']),
    ('KENNEL', ['H44']),
    ('LAUNDR', ['H46', 'H48']),
    ('SWIMMING POOL', ['H56']),
    ('CAFETERIA', ['H84', 'H85', 'H90', 'H91']),
    ('BARS/TAVERNS', ['H86', 'H87']),
    ('BAKERIES', ['H88', 'H89']),
    ('TATTOO', ['J01']),
    ('NURSING', ['J06']),
    ('COOKING SCHOOL', ['J09']),
    ('HOST FACILITY', ['J10']),
    ('SHARED KITCHEN', ['J11', 'J12']),
] %}
select h.health_inspection_id, h.facility_type
from {{ ref('int_health_inspections') }} h
where (h.neighborhood_id is not null or h.supervisor_district_num is not null or h.health_district is not null
       or h.health_subdistrict is not null or h.tenant_id <> 'tenant_sf_citywide')
  and coalesce(h.facility_type, '') not in ('PUBLIC SCHOOL CAFETERIA WITH FOOD PREP', 'Senior Nutrition Center')
  {%- for name, codes in places %}
  and not (substr(coalesce(h.facility_type, ''), 1, 3) in ('{{ codes | join("', '") }}') and coalesce(h.facility_type, '') like '%{{ name }}%')
  {%- endfor %}

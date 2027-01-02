{{ config(materialized='view') }}

select
    {{ parcel_normalize('blklot') }} as parcel_number,
    {{ parcel_normalize('mapblklot') }} as map_parcel_number,
    {{ to_dbl('centroid_latitude') }} as latitude,
    {{ to_dbl('centroid_longitude') }} as longitude,
    {{ to_int('supervisor_district') }} as supervisor_district_num,
    {{ norm_str('analysis_neighborhood') }} as neighborhood_name
from {{ source('sf_civic_raw', 'raw_parcel_locations') }}
where {{ parcel_normalize('blklot') }} is not null

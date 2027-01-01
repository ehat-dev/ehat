{{ config(materialized='table') }}

-- Each code keeps one label and use category on every roll; the unique test on the code fails if that changes.
select distinct
    property_class_code,
    property_class_desc,
    use_code,
    use_definition
from {{ ref('stg_property_tax_rolls') }}
where property_class_code is not null

-- Inspections also carry the city's address id, which names the block without using coordinates: both must agree.
-- And most rows with a block must have found it through an address rather than the nearest midpoint. The publisher adds
-- coordinates late, so recent rows can have no block yet. Shares of fewer than 100 rows say too little to judge.
with address_blocks as (
    select a.eas_base_id as eas_base_id, min(a.block_cnn) as block_cnn
    from {{ ref('dim_addresses') }} a
    where a.block_cnn is not null
    group by a.eas_base_id
),
shares as (
    select 'inspection block equals address id block' as check_name, 0.99 as min_share,
           count(case when i.block_cnn = a.block_cnn then 1 end) as good_rows, count(*) as all_rows
    from {{ ref('int_building_inspections') }} i
    inner join address_blocks a on i.eas_base_id = a.eas_base_id
    {% for model, min_share in [('int_building_inspections', 0.95), ('int_dbi_complaints', 0.95), ('int_parking_citations', 0.85), ('int_speed_camera_daily', 0.85)] %}
    union all
    select '{{ model }} found by address', {{ min_share }}, count(case when block_source = 'address' then 1 end), count(block_source)
    from {{ ref(model) }}
    {% endfor %}
)
select check_name, min_share, good_rows, all_rows
from shares
where all_rows >= 100
  and good_rows < min_share * all_rows

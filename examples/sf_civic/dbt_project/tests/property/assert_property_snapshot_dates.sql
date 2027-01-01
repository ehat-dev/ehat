-- Rows must fit the snapshot date taken from the portal's update time: the development pipeline ends near the
-- quarter end, and no affordable permit is newer than its snapshot. With --as-of a pipeline may be empty.
{%- set missing = 'false' if var('sf_civic_as_of', '') else 'latest_row is null or latest_snapshot is null' %}
select source, latest_row, latest_snapshot
from (
    select 'development' as source, max(status_date) as latest_row, max(snapshot_date) as latest_snapshot
    from {{ ref('fct_development_pipeline') }}
) d
where {{ missing }}
   or abs({{ diff_seconds('latest_snapshot', 'latest_row') }}) > 30 * 86400
union all
select source, latest_row, latest_snapshot
from (
    select 'affordable' as source, max(building_permit_issued_date) as latest_row, max(snapshot_date) as latest_snapshot
    from {{ ref('fct_affordable_housing_pipeline') }}
) a
where {{ missing }}
   or latest_row > latest_snapshot

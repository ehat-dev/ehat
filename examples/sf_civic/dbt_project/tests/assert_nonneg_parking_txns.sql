select txn_id, gross_paid_usd, paid_minutes
from {{ ref('fct_parking_transactions') }}
where gross_paid_usd < 0 or paid_minutes < 0

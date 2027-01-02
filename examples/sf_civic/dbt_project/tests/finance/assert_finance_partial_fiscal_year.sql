-- A voucher month after a year's 30 June proves that day has passed. If the year is still flagged as running, the fetch
-- date passed to dbt is older than the files.
select fiscal_year, max(voucher_month) as last_voucher_month
from {{ ref('stg_vendor_payments_monthly') }}
where is_partial_fiscal_year = 1
group by fiscal_year
having max(voucher_month) > max(concat({{ to_str('fiscal_year') }}, '-06'))

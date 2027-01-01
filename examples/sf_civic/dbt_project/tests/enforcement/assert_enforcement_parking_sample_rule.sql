-- Raw rows must satisfy the preset's rule on the second-to-last character and hold no Muni fare citation (number ending in T).
with preset as (
    select max(preset) as preset from sf_civic_raw._sf_civic_preset_meta
),
rows_checked as (
    select
        c.citation_suffix as citation_suffix,
        substr(c.citation_suffix, 1, 1) as digit,
        p.preset as preset
    from {{ source('sf_civic_raw', 'raw_parking_citations') }} c
    cross join preset p
)
select citation_suffix, digit, preset
from rows_checked
where upper(citation_suffix) like '%T'
   or length(citation_suffix) <> 2
   or digit not in ('1', '3', '5', '7', '9')
   or (preset in ('dev', 'recent') and digit <> '7')
   or (preset = 'medium' and digit not in ('3', '5', '7'))
   -- A custom window does not record which preset's rule it used; full rules allow every odd digit.
   or (coalesce(preset, '') not in ('dev', 'medium', 'recent', 'full', 'full_through_2026') and coalesce(preset, '') not like 'custom%')

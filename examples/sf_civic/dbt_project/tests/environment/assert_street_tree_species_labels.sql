-- Only a record with a Latin name can be identified, and only identified records carry a species.
-- The city can add labels at any time, so the labels and their shares are not checked here.
select tree_id, species, species_status, identified_species
from {{ ref('fct_street_trees') }}
where (species_status = 'identified' and (species_latin_name is null or identified_species is null))
   or (species_status != 'identified' and identified_species is not null)
   or identified_species != lower(species_latin_name)

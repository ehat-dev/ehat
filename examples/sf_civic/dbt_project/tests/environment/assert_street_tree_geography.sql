-- Guards the zero-padded CNN trap: a text match would lose about 70% of trees their block.
with coverage as (
    select
        count(*) as trees,
        count(block_cnn) as trees_with_block
    from {{ ref('int_street_trees') }}
)
select * from coverage
where trees_with_block * 100 < trees * 99

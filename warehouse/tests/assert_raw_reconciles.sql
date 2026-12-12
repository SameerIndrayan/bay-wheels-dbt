-- every raw line is either in fct_trips or in trip_rejects, per source file, with nothing left over
with raw_counts as (
    select source_file, row_count from {{ source('raw', 'load_log') }} where kind = 'trips'
),
fct as (
    select source_file, count(*) as n from {{ ref('fct_trips') }} group by source_file
),
rej as (
    select source_file, count(*) as n from {{ ref('trip_rejects') }} group by source_file
)
select r.source_file, r.row_count, coalesce(f.n, 0) as fct_rows, coalesce(j.n, 0) as rejected_rows
from raw_counts r
left join fct f using (source_file)
left join rej j using (source_file)
where r.row_count != coalesce(f.n, 0) + coalesce(j.n, 0)

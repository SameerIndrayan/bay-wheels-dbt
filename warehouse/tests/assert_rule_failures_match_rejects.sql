-- per source file the first reason rows must equal trip_rejects and the row count must equal the sum of rules_failed
with rej as (
    select source_file, count(*) as n from {{ ref('trip_rejects') }} group by source_file
),
hits as (
    select source_file, count(*) as n from {{ ref('int_trips_validated') }}, range(rules_failed) group by source_file  -- one row per broken rule
),
mart as (
    select source_file, count(*) as n, count(*) filter (where is_first_reason) as n_first
    from {{ ref('trip_rule_failures') }}
    group by source_file
)
select coalesce(r.source_file, m.source_file) as source_file, r.n as rejected_rows, m.n_first, h.n as flag_hits, m.n as mart_rows
from rej r
full join mart m using (source_file)
left join hits h using (source_file)
where r.n is distinct from m.n_first
   or h.n is distinct from m.n

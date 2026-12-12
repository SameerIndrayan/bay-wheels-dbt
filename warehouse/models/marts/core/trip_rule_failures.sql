-- every rule a raw trip line breaks, one row per line and rule, so a line breaking two rules shows up twice
-- trip_rejects keeps only the first rule, this keeps all of them
with v as (
    select * from {{ ref('int_trips_validated') }}
    where reject_reason is not null  -- clean rows break no rule so they would add nothing
)

{% for r in reject_rules() %}
select
    ride_id,
    source_file,
    source_month,
    '{{ r }}'                     as failed_rule,
    {{ loop.index }}              as rule_order,  -- position in the check order, 1 is checked first
    reject_reason,
    reject_reason = '{{ r }}'     as is_first_reason,  -- true on the one row that trip_rejects also counts
    rules_failed
from v
where coalesce(fails_{{ r }}, false)  -- null flag means the rule could not be checked, same as not failed
{{ 'union all' if not loop.last }}
{% endfor %}

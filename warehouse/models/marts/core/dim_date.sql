-- one row per calendar day in the range set by vars date_start and date_end
with days as (
    select unnest(generate_series(date '{{ var("date_start") }}', date '{{ var("date_end") }}', interval 1 day))::date as date_day
)

select
    date_day,
    year(date_day)                                as year,
    month(date_day)                               as month,
    date_trunc('month', date_day)::date           as month_start,
    date_trunc('week', date_day)::date            as week_start,  -- weeks start on monday
    isodow(date_day)                              as iso_day_of_week,
    dayname(date_day)                             as day_name,
    isodow(date_day) in (6, 7)                    as is_weekend
from days

-- one row per local start hour 0 to 23, joins to fct_trips.start_hour
with hours as (
    select unnest(generate_series(0, 23))::integer as hour
)

select
    hour,
    lpad(hour::varchar, 2, '0') || ':00'                 as hour_label,
    case
        when hour between 6 and 11  then 'morning'
        when hour between 12 and 16 then 'afternoon'
        when hour between 17 and 21 then 'evening'
        else 'night'                                      -- 22 to 5
    end                                                   as part_of_day,
    case
        when hour between 7 and 9   then 'am_peak'        -- 07:00 to 09:59, weekday starts jump from 46k at 6 to 119k at 7
        when hour between 16 and 18 then 'pm_peak'        -- 16:00 to 18:59, weekday starts peak at 285k at 17
    end                                                   as commute_peak,
    hour between 7 and 9 or hour between 16 and 18        as is_commute_peak  -- an hour flag, combine with dim_date.is_weekend for weekday commutes
from hours

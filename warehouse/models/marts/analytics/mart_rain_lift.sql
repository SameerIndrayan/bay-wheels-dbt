-- rain vs dry days compared inside the same calendar month and weekday type, so winter does not pass for rain
select
    month_start,
    day_type,
    count(*)                                                    as days,
    count(*) filter (where weather_type = 'rain')               as rain_days,
    count(*) filter (where weather_type = 'dry')                as dry_days,
    count(*) filter (where weather_type = 'light')              as light_days,  -- wet but at most the rain cut, left out of both sides
    avg(trips) filter (where weather_type = 'rain')             as rain_avg_trips,
    avg(trips) filter (where weather_type = 'dry')              as dry_avg_trips,
    avg(trips) filter (where weather_type = 'rain')
        - avg(trips) filter (where weather_type = 'dry')        as rain_trip_gap,  -- trips per day, negative when rain costs rides
    avg(trips) filter (where weather_type = 'rain')
        / nullif(avg(trips) filter (where weather_type = 'dry'), 0) - 1 as rain_lift  -- -0.3 means 30 pct fewer trips, null without both kinds of day
from {{ ref('mart_daily_trips') }}
group by month_start, day_type

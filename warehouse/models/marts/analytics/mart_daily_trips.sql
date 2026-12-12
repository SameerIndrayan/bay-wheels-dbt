-- one row per calendar day from the first to the last day with a clean trip, with a 28 day moving average and a month index
with trips as (
    select
        start_date,
        count(*)                                        as trips,
        count(*) filter (where rider_type = 'member')   as member_trips
    from {{ ref('fct_trips') }}
    group by start_date
),

span as (
    select min(start_date) as first_day, max(start_date) as last_day from trips
),

days as (
    -- the date spine, so a day with no trip is a row with 0 and rows between 27 preceding means 28 days not 28 trip days
    select d.date_day, d.month_start, d.year, d.iso_day_of_week, d.is_weekend
    from {{ ref('dim_date') }} d
    cross join span s
    where d.date_day between s.first_day and s.last_day
),

daily as (
    select
        d.*,
        coalesce(t.trips, 0)          as trips,
        coalesce(t.member_trips, 0)   as member_trips,
        w.precipitation_mm,
        w.weather_type
    from days d
    left join trips t on t.start_date = d.date_day
    left join {{ ref('dim_weather_day') }} w on w.weather_date = d.date_day
)

select
    date_day,
    month_start,
    iso_day_of_week,
    case when is_weekend then 'weekend' else 'weekday' end              as day_type,
    trips,
    member_trips,
    precipitation_mm,
    weather_type,
    count(*) over last_28                                               as ma28_days,  -- under 28 only in the first 27 days
    case when count(*) over last_28 = 28 then avg(trips) over last_28 end as trips_ma28,  -- null until a full window
    avg(trips) over (partition by month_start)                          as month_avg_trips,
    avg(trips) over (partition by year)                                 as year_avg_trips,
    avg(trips) over (partition by month_start)
        / nullif(avg(trips) over (partition by year), 0)                as month_index  -- 1.2 means the month runs 20 pct above the yearly daily mean
from daily
window last_28 as (order by date_day rows between 27 preceding and current row)

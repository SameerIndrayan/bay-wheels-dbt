-- the daily series has no gaps and holds every clean trip, the 28 day average matches a plain self join, and the lift cells add up
with d as (
    select * from {{ ref('mart_daily_trips') }}
),

-- the same 28 day mean worked out with a date range join instead of the window frame
by_join as (
    select a.date_day, avg(b.trips) as ma, count(*) as n
    from d a
    join d b on b.date_day between a.date_day - interval 27 day and a.date_day
    group by a.date_day
),

problems as (
    select 'day missing from the series' as problem, count(*)::varchar as detail
    from d
    having count(*) <> datediff('day', min(date_day), max(date_day)) + 1

    union all

    select 'trips do not add up', sum(trips)::varchar
    from d
    having sum(trips) <> (select count(*) from {{ ref('fct_trips') }})

    union all

    select 'moving average off', d.date_day::varchar
    from d join by_join j using (date_day)
    where d.ma28_days <> j.n
       or (j.n = 28 and abs(d.trips_ma28 - j.ma) > 1e-9)
       or (j.n < 28 and d.trips_ma28 is not null)

    union all

    select 'lift cell days do not add up', month_start::varchar || ' ' || day_type
    from {{ ref('mart_rain_lift') }}
    where rain_days + dry_days + light_days > days

    union all

    select 'lift cells miss days', count(*)::varchar
    from {{ ref('mart_rain_lift') }}
    having sum(days) <> (select count(*) from d)
)

select * from problems

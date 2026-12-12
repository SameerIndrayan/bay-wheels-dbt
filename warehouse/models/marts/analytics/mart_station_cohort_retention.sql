-- cohort triangle: stations grouped by first active month, share still active k months later and the member mix
with activity as (
    select * from {{ ref('mart_station_month_activity') }}
),

last_month as (
    select max(activity_month) as last_month from activity  -- months after this are not in the data yet
),

cohorts as (
    select cohort_month, count(distinct station_code) as cohort_stations
    from activity
    group by cohort_month
),

grid as (
    -- every month from the cohort month up to the last month with data, so a month with no active station still gets a row
    select c.cohort_month, c.cohort_stations, k.months_since_first::int as months_since_first
    from cohorts c
    cross join last_month l
    cross join unnest(range(0, datediff('month', c.cohort_month, l.last_month) + 1)) as k(months_since_first)
),

-- rides are counted once per ride, a trip between two stations of the same cohort is one ride not two
rides as (
    select
        s.cohort_month,
        datediff('month', s.cohort_month, t.activity_month)  as months_since_first,
        count(distinct t.ride_id)                            as rides,
        count(distinct t.ride_id) filter (where t.rider_type = 'member') as member_rides,
        count(distinct t.ride_id) filter (where t.rider_type = 'casual') as casual_rides
    from (
        select start_station_code as station_code, date_trunc('month', started_at)::date as activity_month, ride_id, rider_type
        from {{ ref('fct_trips') }} where start_station_code is not null
        union all
        select end_station_code, date_trunc('month', ended_at)::date, ride_id, rider_type
        from {{ ref('fct_trips') }} where end_station_code is not null
    ) t
    join (select distinct station_code, cohort_month from activity) s using (station_code)
    group by 1, 2
),

active as (
    select cohort_month, months_since_first, count(*) as active_stations
    from activity
    group by 1, 2
)

select
    g.cohort_month,
    g.months_since_first,
    (g.cohort_month + to_months(g.months_since_first))::date  as activity_month,
    g.cohort_stations,
    coalesce(a.active_stations, 0)                            as active_stations,
    coalesce(a.active_stations, 0) / g.cohort_stations        as share_active,
    coalesce(r.rides, 0)                                      as rides,
    coalesce(r.member_rides, 0)                               as member_rides,
    coalesce(r.casual_rides, 0)                               as casual_rides,
    r.member_rides / r.rides                                  as member_share,  -- null when no station of the cohort was active
    -- member share in the cohort's first month, so the drift is this minus that
    first_value(r.member_rides / r.rides) over (
        partition by g.cohort_month order by g.months_since_first
        rows between unbounded preceding and unbounded following
    )                                                         as first_month_member_share
from grid g
left join active a using (cohort_month, months_since_first)
left join rides r using (cohort_month, months_since_first)

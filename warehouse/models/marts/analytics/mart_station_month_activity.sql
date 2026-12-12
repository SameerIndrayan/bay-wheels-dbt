-- one row per station and calendar month with at least one clean trip, tagged with the station's cohort month
with touches as (
    -- a trip touches its start station in the month it started
    select start_station_code as station_code, date_trunc('month', started_at)::date as activity_month, ride_id, rider_type
    from {{ ref('fct_trips') }} where start_station_code is not null
    union  -- not union all, so a round trip in one month counts once at its station
    -- and its end station in the month it was docked, same rule as fct_station_hour
    select end_station_code, date_trunc('month', ended_at)::date, ride_id, rider_type
    from {{ ref('fct_trips') }} where end_station_code is not null
),

months as (
    select
        station_code,
        activity_month,
        count(*)                                        as rides,
        count(*) filter (where rider_type = 'member')   as member_rides,
        count(*) filter (where rider_type = 'casual')   as casual_rides
    from touches
    group by station_code, activity_month
),

tagged as (
    select
        *,
        -- the cohort is the first month the station shows up with a clean trip
        first_value(activity_month) over (
            partition by station_code order by activity_month
            rows between unbounded preceding and unbounded following
        ) as cohort_month,
        -- previous active month, null on the first one
        lag(activity_month) over (partition by station_code order by activity_month) as previous_active_month
    from months
)

select
    station_code,
    cohort_month,
    activity_month,
    datediff('month', cohort_month, activity_month)          as months_since_first,
    datediff('month', previous_active_month, activity_month) as months_since_previous_active,  -- 1 means no gap, null on the first month
    rides,
    member_rides,
    casual_rides,
    member_rides / rides                                     as member_share  -- rides is never 0 here
from tagged

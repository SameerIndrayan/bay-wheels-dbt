-- station demand ranking: starts, ends, rank, share and running share of all station starts
with starts as (
    select start_station_code as station_code, count(*) as trips_started
    from {{ ref('fct_trips') }} where start_station_code is not null group by 1
),

ends as (
    select end_station_code as station_code, count(*) as trips_ended
    from {{ ref('fct_trips') }} where end_station_code is not null group by 1
),

joined as (
    select
        d.station_code,
        d.station_name,
        d.capacity,
        coalesce(s.trips_started, 0) as trips_started,
        coalesce(e.trips_ended, 0)   as trips_ended
    from {{ ref('dim_station') }} d
    left join starts s using (station_code)
    left join ends e using (station_code)
)

select
    station_code,
    station_name,
    capacity,
    trips_started,
    trips_ended,
    trips_ended - trips_started                                         as net_bikes_gained,
    -- ties share a rank and the next rank is skipped, like 1, 2, 2, 4
    rank() over (order by trips_started desc)                           as demand_rank,
    trips_started / sum(trips_started) over ()                          as share_of_starts,
    -- running total down the ranking, station_code breaks ties so the order is stable
    sum(trips_started) over (order by trips_started desc, station_code rows between unbounded preceding and current row)
        / sum(trips_started) over ()                                    as cumulative_share,
    ntile(4) over (order by trips_started desc, station_code)           as demand_quartile
from joined

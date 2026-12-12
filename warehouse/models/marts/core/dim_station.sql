-- one row per station code, from the gbfs snapshot plus any code seen in clean trips that the feed no longer has
with clean as (
    select * from {{ ref('int_trips_validated') }} where reject_reason is null
),

seen as (
    select station_code, arg_max(station_name, started_at) as last_trip_name,
           min(started_at) as first_trip_at, max(started_at) as last_trip_at
    from (
        select start_station_code as station_code, start_station_name as station_name, started_at from clean
        union all
        select end_station_code, end_station_name, started_at from clean
    )
    where station_code is not null
    group by station_code
)

select
    coalesce(g.station_code, s.station_code)        as station_code,
    -- prefer today's feed name, fall back to the most recent name in the trips
    coalesce(g.station_name, s.last_trip_name)      as station_name,
    g.gbfs_station_id,
    g.lat,
    g.lon,
    g.capacity,
    g.region_id,
    g.station_code is not null                      as in_current_feed,
    s.first_trip_at,
    s.last_trip_at
from {{ ref('stg_stations') }} g
full outer join seen s on g.station_code = s.station_code

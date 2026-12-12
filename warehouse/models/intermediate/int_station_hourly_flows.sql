-- trips out and trips in per station, clock hour and source month
with events as (
    select
        start_station_code              as station_code,
        date_trunc('hour', started_at)  as hour_start,  -- a ride leaving at 8:50 is out in the 8:00 hour
        source_month,
        1                               as trip_out,
        0                               as trip_in
    from {{ ref('fct_trips') }}
    where start_station_code is not null  -- dockless starts have no station to take a bike from

    union all

    select
        end_station_code,
        date_trunc('hour', ended_at),  -- and in at the hour it was docked, which can be the next hour or day
        source_month,
        0,
        1
    from {{ ref('fct_trips') }}
    where end_station_code is not null  -- dockless ends never give a station a bike
)

select
    station_code,
    hour_start,
    source_month,  -- kept so fct_station_hour knows which file each count came from
    sum(trip_out)                 as trips_out,
    sum(trip_in)                  as trips_in,
    sum(trip_in) - sum(trip_out)  as net_flow
from events
group by station_code, hour_start, source_month

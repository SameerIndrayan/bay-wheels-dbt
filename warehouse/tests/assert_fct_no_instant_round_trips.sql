-- impossible trip: back at the same dock in under two minutes is a re-dock, not a ride
select ride_id, start_station_code, duration_seconds
from {{ ref('fct_trips') }}
where start_station_code = end_station_code and duration_seconds < 120

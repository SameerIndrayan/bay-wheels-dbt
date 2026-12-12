-- grain of fct_station_hour is one row per station and clock hour
select station_code, hour_start, count(*) as n
from {{ ref('fct_station_hour') }}
group by station_code, hour_start
having count(*) > 1

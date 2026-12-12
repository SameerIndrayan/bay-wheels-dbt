-- same grain as fct_station_hour, the join to dim_station must not add rows
select station_code, hour_start, count(*) as n
from {{ ref('mart_rebalancing_shortage') }}
group by station_code, hour_start
having count(*) > 1

-- impossible trip: a start or end point outside the bay area box
select ride_id, start_lat, start_lon, end_lat, end_lon
from {{ ref('fct_trips') }}
where not {{ in_bay_area('start_lat', 'start_lon') }}
   or not coalesce({{ in_bay_area('end_lat', 'end_lon') }}, end_station_code is not null)

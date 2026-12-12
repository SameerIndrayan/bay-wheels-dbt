-- every raw trip line that did not make it to fct_trips and the reason
select
    ride_id,
    reject_reason,
    source_file,
    source_month,
    started_at,
    ended_at,
    duration_seconds,
    start_station_code,
    end_station_code,
    rider_type,
    bike_type
from {{ ref('int_trips_validated') }}
where reject_reason is not null

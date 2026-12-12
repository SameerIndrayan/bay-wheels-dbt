{{ config(
    materialized='incremental',
    unique_key='ride_id',
    incremental_strategy='delete+insert',
    on_schema_change='fail'
) }}

-- one row per clean ride, grain is ride_id
select
    ride_id,
    started_at::date                     as start_date,
    hour(started_at)                     as start_hour,
    started_at,
    ended_at,
    duration_seconds,
    round({{ haversine_km('start_lat', 'start_lon', 'end_lat', 'end_lon') }}, 3) as distance_km,
    start_station_code,
    end_station_code,
    rider_type,
    bike_type,
    is_dockless_start,
    is_dockless_end,
    start_lat,
    start_lon,
    end_lat,
    end_lon,
    source_file,
    source_month
from {{ ref('int_trips_validated') }}
where reject_reason is null
{% if is_incremental() %}
  -- only months whose file is not in the table yet, so a rerun with no new file inserts nothing
  and source_file not in (select distinct source_file from {{ this }})
{% endif %}

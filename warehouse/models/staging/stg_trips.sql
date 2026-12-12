-- one row per raw trip line, typed and renamed, nothing dropped here
with src as (
    select * from {{ source('raw', 'trips') }}
)

select
    nullif(trim(ride_id), '')                         as ride_id,
    lower(rideable_type)                              as bike_type,
    -- times are local pacific time with no zone in the file, try_cast turns junk into null instead of failing
    try_cast(started_at as timestamp)                 as started_at,
    try_cast(ended_at as timestamp)                   as ended_at,
    nullif(trim(start_station_id), '')                as start_station_code,
    nullif(trim(start_station_name), '')              as start_station_name,
    nullif(trim(end_station_id), '')                  as end_station_code,
    nullif(trim(end_station_name), '')                as end_station_name,
    try_cast(start_lat as double)                     as start_lat,
    try_cast(start_lng as double)                     as start_lon,
    try_cast(end_lat as double)                       as end_lat,
    try_cast(end_lng as double)                       as end_lon,
    lower(member_casual)                              as rider_type,
    date_diff('millisecond', try_cast(started_at as timestamp), try_cast(ended_at as timestamp)) / 1000.0
                                                      as duration_seconds,
    _source_file                                      as source_file,
    -- yyyymm prefix of the file name is the month the file covers
    strptime(left(_source_file, 6) || '01', '%Y%m%d')::date as source_month,
    _loaded_at                                        as loaded_at
from src

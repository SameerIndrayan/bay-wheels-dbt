-- one row per station in the gbfs snapshot
with doc as (
    select payload, _source_file from {{ source('raw', 'stations') }}
),

stations as (
    select
        unnest(
            from_json(payload -> '$.data.stations',
                '[{"station_id":"VARCHAR","short_name":"VARCHAR","name":"VARCHAR","lat":"DOUBLE","lon":"DOUBLE","capacity":"INTEGER","region_id":"VARCHAR"}]'),
            recursive := true
        ),
        _source_file
    from doc
)

select
    short_name   as station_code,  -- trips use this short code, not the uuid
    station_id   as gbfs_station_id,
    name         as station_name,
    lat,
    lon,
    capacity,
    region_id,
    _source_file as source_file
from stations
-- a few feed entries have no short code, trips can never point at them
where short_name is not null

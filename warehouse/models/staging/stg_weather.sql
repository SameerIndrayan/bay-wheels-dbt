-- one row per day from the open-meteo arrays
with doc as (
    select
        from_json(payload -> '$.daily',
            '{"time":["DATE"],"temperature_2m_max":["DOUBLE"],"temperature_2m_min":["DOUBLE"],"precipitation_sum":["DOUBLE"],"wind_speed_10m_max":["DOUBLE"]}') as d
    from {{ source('raw', 'weather_daily') }}
)

select
    -- unnest of several lists in one select walks them side by side
    unnest(d.time)               as weather_date,
    unnest(d.temperature_2m_max) as temp_max_c,
    unnest(d.temperature_2m_min) as temp_min_c,
    unnest(d.precipitation_sum)  as precipitation_mm,
    unnest(d.wind_speed_10m_max) as wind_max_kmh
from doc

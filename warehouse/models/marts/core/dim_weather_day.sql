-- one row per day that open-meteo has weather for, joins to fct_trips.start_date
select
    weather_date,
    temp_max_c,
    temp_min_c,
    precipitation_mm,
    wind_max_kmh,
    precipitation_mm > {{ var('rain_mm_threshold') }}       as is_rain_day,  -- strictly over the threshold so exactly 2.0 mm is not rain
    case
        when precipitation_mm is null then null                             -- no reading, unknown not dry
        when precipitation_mm = 0 then 'dry'
        when precipitation_mm <= {{ var('rain_mm_threshold') }} then 'light'  -- wet but under the rain cut, kept apart from dry
        else 'rain'
    end                                                     as weather_type
from {{ ref('stg_weather') }}

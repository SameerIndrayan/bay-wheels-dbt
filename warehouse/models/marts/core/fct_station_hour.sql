{{ config(
    materialized='incremental',
    unique_key=['station_code', 'hour_start'],
    incremental_strategy='delete+insert',
    on_schema_change='fail'
) }}

-- one row per station and clock hour with at least one trip out or in
with flows as (
    select * from {{ ref('int_station_hourly_flows') }}
)

{% if is_incremental() %}
, touched as (
    -- station hours that got a trip from a month not in the table yet
    select distinct station_code, hour_start
    from flows
    where source_month not in (select distinct unnest(source_months) from {{ this }})
)
{% endif %}

select
    f.station_code,
    f.hour_start,
    f.hour_start::date              as flow_date,  -- joins to dim_date
    hour(f.hour_start)              as hour_of_day,  -- joins to dim_time_of_day
    sum(f.trips_out)::int           as trips_out,
    sum(f.trips_in)::int            as trips_in,
    sum(f.net_flow)::int            as net_flow,
    list(distinct f.source_month order by f.source_month) as source_months  -- a 1 june 00:00 hour can get ends from the may file and starts from june
from flows f
{% if is_incremental() %}
-- rebuild a touched hour from every month, not only the new one, so earlier counts in it are kept
join touched t on t.station_code = f.station_code and t.hour_start = f.hour_start
{% endif %}
group by f.station_code, f.hour_start

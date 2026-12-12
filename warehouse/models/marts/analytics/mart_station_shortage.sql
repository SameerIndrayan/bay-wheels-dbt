-- one row per station: its worst hour of the year and how often the drain beat its capacity
with hours as (
    select * from {{ ref('mart_rebalancing_shortage') }}
),

worst as (
    select
        station_code,
        hour_start         as worst_hour_start,
        hour_of_day        as worst_hour_of_day,
        running_net_flow   as worst_running_net_flow
    from (
        select
            *,
            -- lowest running net flow first, the earliest hour wins a tie
            row_number() over (partition by station_code order by running_net_flow, hour_start) as rn
        from hours
    )
    where rn = 1
),

totals as (
    select
        station_code,
        any_value(capacity)                                     as capacity,  -- one value per station
        count(*)                                                as active_hours,
        count(*) filter (where is_over_capacity)                as shortage_hours,
        count(distinct flow_date) filter (where is_over_capacity) as shortage_days
    from hours
    group by station_code
),

typical as (
    select station_code, hour_of_day as typical_shortage_hour
    from (
        select
            station_code,
            hour_of_day,
            -- hour of day seen most often among the shortage hours, the earlier hour wins a tie
            row_number() over (partition by station_code order by count(*) desc, hour_of_day) as rn
        from hours
        where is_over_capacity
        group by station_code, hour_of_day
    )
    where rn = 1
)

select
    t.station_code,
    d.station_name,
    t.capacity,
    t.active_hours,
    w.worst_hour_start,
    w.worst_hour_of_day,
    w.worst_running_net_flow,
    greatest(-w.worst_running_net_flow, 0)                       as worst_cumulative_net_outflow,
    case when t.capacity is null then null else t.shortage_hours end as shortage_hours,  -- unknown capacity, unknown shortage
    case when t.capacity is null then null else t.shortage_days end  as shortage_days,
    y.typical_shortage_hour,
    -- nulls sort last so stations without a capacity do not push anyone down, then their rank is blanked
    case when t.capacity is null then null
         else rank() over (order by case when t.capacity is null then null else t.shortage_hours end desc nulls last) end as shortage_rank
from totals t
join worst w using (station_code)
left join typical y using (station_code)  -- no row when the station never ran short
left join {{ ref('dim_station') }} d using (station_code)

-- running net flow per station hour, reset every midnight and every month
with hours as (
    select
        h.station_code,
        h.hour_start,
        h.flow_date,
        date_trunc('month', h.hour_start)::date as flow_month,  -- month of the hour itself, not the source file
        h.hour_of_day,
        h.trips_out,
        h.trips_in,
        h.net_flow,
        d.capacity  -- docks in today's gbfs snapshot, null for codes no longer in the feed
    from {{ ref('fct_station_hour') }} h
    left join {{ ref('dim_station') }} d using (station_code)
),

running as (
    select
        *,
        -- hours with no trips have no row but add 0, so the running total over the sparse rows is still right
        sum(net_flow) over (
            partition by station_code, flow_date order by hour_start
            rows between unbounded preceding and current row
        )::int as running_net_flow,
        -- same sum over the month, used by the check that the month ends at total in minus out
        sum(net_flow) over (
            partition by station_code, flow_month order by hour_start
            rows between unbounded preceding and current row
        )::int as month_running_net_flow
    from hours
)

select
    station_code,
    hour_start,
    flow_date,
    flow_month,
    hour_of_day,
    trips_out,
    trips_in,
    net_flow,
    running_net_flow,
    month_running_net_flow,
    greatest(-running_net_flow, 0)  as cumulative_net_outflow,  -- bikes lost since midnight, 0 when the station gained
    capacity,
    -- even a station that was full at midnight would be empty by now without a van refill
    case when capacity is null then null else -running_net_flow > capacity end as is_over_capacity
from running

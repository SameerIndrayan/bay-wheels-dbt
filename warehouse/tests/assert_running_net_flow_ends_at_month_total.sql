-- at each station's last hour of a month the month running net flow must equal that month's trips in minus trips out
with last_hour as (
    select station_code, flow_month, month_running_net_flow
    from (
        select *, row_number() over (partition by station_code, flow_month order by hour_start desc) as rn
        from {{ ref('mart_rebalancing_shortage') }}
    )
    where rn = 1  -- latest hour with a trip, later empty hours would add 0
),

-- counted again straight from fct_trips so the check does not reuse fct_station_hour
moves as (
    select start_station_code as station_code, date_trunc('month', started_at)::date as flow_month, -1 as delta
    from {{ ref('fct_trips') }} where start_station_code is not null
    union all
    select end_station_code, date_trunc('month', ended_at)::date, 1  -- in at the month it was docked
    from {{ ref('fct_trips') }} where end_station_code is not null
),

totals as (
    select station_code, flow_month, sum(delta) as month_net
    from moves
    group by station_code, flow_month
)

select coalesce(l.station_code, t.station_code) as station_code,
       coalesce(l.flow_month, t.flow_month)     as flow_month,
       l.month_running_net_flow,
       t.month_net
from last_hour l
full join totals t on l.station_code = t.station_code and l.flow_month = t.flow_month
where l.month_running_net_flow is distinct from t.month_net

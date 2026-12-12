-- per station every out in fct_station_hour is a clean station start and every in a clean station end
with trips as (
    select station_code, sum(n_out) as n_out, sum(n_in) as n_in
    from (
        select start_station_code as station_code, 1 as n_out, 0 as n_in from {{ ref('fct_trips') }} where start_station_code is not null
        union all
        select end_station_code, 0, 1 from {{ ref('fct_trips') }} where end_station_code is not null
    )
    group by station_code
),
hours as (
    select station_code, sum(trips_out) as n_out, sum(trips_in) as n_in
    from {{ ref('fct_station_hour') }}
    group by station_code
)
select coalesce(t.station_code, h.station_code) as station_code, t.n_out, h.n_out as hour_out, t.n_in, h.n_in as hour_in
from trips t
full join hours h using (station_code)
where t.n_out is distinct from h.n_out
   or t.n_in is distinct from h.n_in

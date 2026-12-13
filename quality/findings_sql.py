"""the named queries behind docs/findings.md, one per number group, printed under the finding that uses them"""

# each query is printed under its finding so a reader can rerun it with --query name
QUERIES = {
    # which files the numbers come from, so the doc can say sample or full year
    "source": """
select count(*) as trip_files,
       min(left(source_file, 6)) as first_month,
       max(left(source_file, 6)) as last_month,
       bool_and(source_file like '%.zip') as all_full_files,
       sum(row_count) as raw_rows
from raw.load_log where kind = 'trips'""",

    "demand_top": """
select demand_rank, station_code, station_name, trips_started,
       round(100 * share_of_starts, 2) as share_pct,
       round(100 * cumulative_share, 2) as cumulative_pct
from marts.mart_station_demand
order by demand_rank, station_code
limit 5""",

    "demand_spread": """
select count(*) as stations,
       count(*) filter (where trips_started > 0) as stations_with_starts,
       sum(trips_started) as station_starts,
       min(demand_rank) filter (where cumulative_share >= 0.5) as stations_for_half,  -- first rank where the running share reaches 50 pct
       count(*) filter (where demand_quartile = 1) as top_quartile_stations,
       round(100 * sum(share_of_starts) filter (where demand_quartile = 1), 2) as top_quartile_pct,
       round(100 * sum(share_of_starts) filter (where demand_quartile = 4), 2) as bottom_quartile_pct
from marts.mart_station_demand""",

    # yearly trips ended minus started, the drain the vans have to make up
    "demand_net": """
select station_code, station_name, trips_started, trips_ended, net_bikes_gained
from marts.mart_station_demand
where net_bikes_gained = (select min(net_bikes_gained) from marts.mart_station_demand)
   or net_bikes_gained = (select max(net_bikes_gained) from marts.mart_station_demand)
order by net_bikes_gained, station_code""",

    "shortage_totals": """
select count(*) filter (where is_over_capacity) as shortage_hours,
       count(distinct station_code) filter (where is_over_capacity) as stations_short,
       count(distinct (station_code, flow_date)) filter (where is_over_capacity) as station_days,
       count(*) filter (where is_over_capacity and hour_of_day between 15 and 19) as hours_15_to_19,
       count(*) filter (where is_over_capacity and isodow(flow_date) < 6) as weekday_hours,
       (select count(*) from marts.mart_station_shortage where capacity is not null) as stations_with_capacity
from marts.mart_rebalancing_shortage""",

    "shortage_top": """
select shortage_rank, station_code, station_name, capacity, shortage_hours, shortage_days,
       typical_shortage_hour, worst_hour_start::varchar as worst_hour, worst_running_net_flow
from marts.mart_station_shortage
where shortage_hours > 0
order by shortage_rank, station_code
limit 5""",

    # do the stations that run dry within a day also lose the most bikes over the year
    "shortage_vs_net": """
with short as (
    select station_code from marts.mart_station_shortage
    where shortage_rank <= 10 and shortage_hours > 0
),
net as (
    select station_code, rank() over (order by net_bikes_gained) as net_loss_rank
    from marts.mart_station_demand
)
select count(*) as top_shortage_stations,
       count(*) filter (where net_loss_rank <= 10) as also_top10_net_loss
from short join net using (station_code)""",

    "cohort_triangle": """
select strftime(cohort_month, '%Y-%m') as cohort,
       any_value(cohort_stations) as stations,
       max(round(100 * share_active, 2)) filter (where months_since_first = 1) as active_m1_pct,
       max(round(100 * share_active, 2)) filter (where months_since_first = 3) as active_m3_pct,
       max(round(100 * member_share, 2)) filter (where months_since_first = 0) as member_m0_pct,
       max(round(100 * member_share, 2)) filter (where months_since_first = 3) as member_m3_pct
from marts.mart_station_cohort_retention
group by cohort_month
order by cohort_month""",

    # the first cohort in its last month of data
    "cohort_first_last": """
select strftime(cohort_month, '%Y-%m') as cohort,
       strftime(activity_month, '%Y-%m') as last_month,
       cohort_stations, active_stations,
       round(100 * share_active, 2) as active_pct,
       round(100 * first_month_member_share, 2) as member_first_pct,
       round(100 * member_share, 2) as member_last_pct
from marts.mart_station_cohort_retention
where cohort_month = (select min(cohort_month) from marts.mart_station_cohort_retention)
qualify months_since_first = max(months_since_first) over ()""",

    # the later cohorts pooled, first month vs three months on, rides not stations
    "cohort_later_mix": """
select count(distinct cohort_month) as cohorts,
       sum(cohort_stations) filter (where months_since_first = 0) as stations,
       round(100 * sum(member_rides) filter (where months_since_first = 0)
                 / sum(rides) filter (where months_since_first = 0), 2) as member_m0_pct,
       round(100 * sum(member_rides) filter (where months_since_first = 3)
                 / sum(rides) filter (where months_since_first = 3), 2) as member_m3_pct
from marts.mart_station_cohort_retention
where cohort_month > (select min(cohort_month) from marts.mart_station_cohort_retention)
  and cohort_month + interval 3 month <= (select max(activity_month) from marts.mart_station_cohort_retention)""",

    "season_months": """
select strftime(month_start, '%Y-%m') as month,
       round(any_value(month_avg_trips), 0) as avg_daily_trips,
       round(any_value(month_index), 3) as month_index
from marts.mart_daily_trips
group by month_start
order by month_start""",

    "season_year": """
select count(*) as days, sum(trips) as trips, round(avg(trips), 1) as avg_daily_trips,
       (select date_day::varchar from marts.mart_daily_trips where trips_ma28 is not null
        order by trips_ma28, date_day limit 1) as ma28_low_day,
       (select round(min(trips_ma28), 0) from marts.mart_daily_trips) as ma28_low,
       (select date_day::varchar from marts.mart_daily_trips where trips_ma28 is not null
        order by trips_ma28 desc, date_day limit 1) as ma28_high_day,
       (select round(max(trips_ma28), 0) from marts.mart_daily_trips) as ma28_high
from marts.mart_daily_trips""",

    # plain rain vs dry gap, season and all
    "rain_plain": """
select count(*) filter (where weather_type = 'rain') as rain_days,
       count(*) filter (where weather_type = 'dry') as dry_days,
       round(avg(trips) filter (where weather_type = 'rain'), 0) as rain_avg,
       round(avg(trips) filter (where weather_type = 'dry'), 0) as dry_avg,
       round(100 * (avg(trips) filter (where weather_type = 'rain')
                    / avg(trips) filter (where weather_type = 'dry') - 1), 1) as plain_lift_pct
from marts.mart_daily_trips""",

    # each rain day against the dry days of its own month and weekday type, cells weighted by their rain days
    "rain_matched": """
select coalesce(day_type, 'all') as day_type,
       count(*) as cells,
       count(*) filter (where rain_lift < 0) as cells_negative,
       sum(rain_days) as rain_days,
       round(100 * (sum(rain_days * rain_avg_trips) / sum(rain_days * dry_avg_trips) - 1), 1) as matched_lift_pct
from marts.mart_rain_lift
where rain_lift is not null
group by rollup (day_type)
order by day_type nulls first""",
}

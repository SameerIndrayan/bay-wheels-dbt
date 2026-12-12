# Findings from the 2024 run

Built by `python -m quality.findings` from 12 trip files (the full monthly files in data/raw), months 202401 to 202412, 3,353,269 raw rows.
Each section below gives one finding and the queries behind every number in it. `python -m quality.findings --query <name>` prints one query's rows, and `python -m quality.findings --check` fails if this file no longer matches the warehouse.

To rebuild the warehouse first: `python -m extract.download --first 202401 --last 202412 --out data/raw` then `python -m pipeline.run --src data/raw --full-refresh`.

## 1. Station demand (`mart_station_demand`)

**The top quarter of stations holds 72.33% of station starts, the busiest one 1.24%.** 583 of the 674 stations in `dim_station` had at least one clean start, 3,134,138 station starts in all. The busiest, Market St at Steuart St, holds only 1.24% of them and the top five together 4.97%. It takes 96 stations to reach half of all starts, and the top demand quartile (169 stations) holds 72.33% and the bottom quartile 0.42%.

Over the whole year the station that loses the most bikes (trips ended minus trips started) is Koshland Park (SF-K21, 18,555 out, 15,279 in, -3,276), and the one that gains the most is San Francisco Caltrain Station - Townsend St (SF-J29, 32,006 out, 35,167 in, +3,161).

| Rank | Station | Trips started | Share | Running share |
|---:|---|---:|---:|---:|
| 1 | Market St at Steuart St (SF-E29-2) | 38,807 | 1.24% | 1.24% |
| 2 | San Francisco Caltrain Station - Townsend St (SF-J29) | 32,006 | 1.02% | 2.26% |
| 3 | Powell St BART North (SF-G27) | 29,467 | 0.94% | 3.2% |
| 4 | Market St at 10th St (SF-J23-1) | 27,791 | 0.89% | 4.09% |
| 5 | Montgomery St BART (SF-F28-2) | 27,778 | 0.89% | 4.97% |

`python -m quality.findings --query demand_top`

```sql
select demand_rank, station_code, station_name, trips_started,
       round(100 * share_of_starts, 2) as share_pct,
       round(100 * cumulative_share, 2) as cumulative_pct
from marts.mart_station_demand
order by demand_rank, station_code
limit 5
```

`python -m quality.findings --query demand_spread`

```sql
select count(*) as stations,
       count(*) filter (where trips_started > 0) as stations_with_starts,
       sum(trips_started) as station_starts,
       min(demand_rank) filter (where cumulative_share >= 0.5) as stations_for_half,  -- first rank where the running share reaches 50 pct
       count(*) filter (where demand_quartile = 1) as top_quartile_stations,
       round(100 * sum(share_of_starts) filter (where demand_quartile = 1), 2) as top_quartile_pct,
       round(100 * sum(share_of_starts) filter (where demand_quartile = 4), 2) as bottom_quartile_pct
from marts.mart_station_demand
```

`python -m quality.findings --query demand_net`

```sql
select station_code, station_name, trips_started, trips_ended, net_bikes_gained
from marts.mart_station_demand
where net_bikes_gained = (select min(net_bikes_gained) from marts.mart_station_demand)
   or net_bikes_gained = (select max(net_bikes_gained) from marts.mart_station_demand)
order by net_bikes_gained, station_code
```

## 2. Rebalancing shortages (`mart_rebalancing_shortage`, `mart_station_shortage`)

**683 station hours ran dry, 49.5% of them between 15:00 and 19:59, and Koshland Park has 19.0% on its own.** An hour counts when a station has lost more bikes since midnight than it has docks, so even a full station would be empty without a van. The 683 hours (338 between 15:00 and 19:59, 596 on weekdays) fall at 46 of the 544 stations with a known capacity, on 198 station days. Koshland Park has 130 of them on 36 days, most often at 18:00, and its worst hour was 2024-06-11 18:00 at -39 against 27 docks.

The same stations drain over the whole year: 5 of the 10 stations with the most shortage hours are among the 10 largest yearly net losers in `mart_station_demand`. This is a lower bound, since a station rarely starts the day full, and it uses today's GBFS capacity.

| Rank | Station | Docks | Shortage hours | Days | Most common hour | Worst hour (running net flow) |
|---:|---|---:|---:|---:|---:|---|
| 1 | Koshland Park (SF-K21) | 27 | 130 | 36 | 18 | 2024-06-11 18:00 (-39) |
| 2 | Webster St at Clay St (SF-E20) | 19 | 91 | 24 | 16 | 2024-09-11 19:00 (-26) |
| 3 | Leavenworth St at Broadway (SF-D24) | 19 | 50 | 15 | 18 | 2024-05-19 11:00 (-28) |
| 4 | Pierce St at Haight St (SF-K20) | 27 | 43 | 9 | 16 | 2024-09-17 21:00 (-39) |
| 5 | Page St at Scott St (SF-K19) | 27 | 41 | 11 | 17 | 2024-12-11 15:00 (-37) |

`python -m quality.findings --query shortage_totals`

```sql
select count(*) filter (where is_over_capacity) as shortage_hours,
       count(distinct station_code) filter (where is_over_capacity) as stations_short,
       count(distinct (station_code, flow_date)) filter (where is_over_capacity) as station_days,
       count(*) filter (where is_over_capacity and hour_of_day between 15 and 19) as hours_15_to_19,
       count(*) filter (where is_over_capacity and isodow(flow_date) < 6) as weekday_hours,
       (select count(*) from marts.mart_station_shortage where capacity is not null) as stations_with_capacity
from marts.mart_rebalancing_shortage
```

`python -m quality.findings --query shortage_top`

```sql
select shortage_rank, station_code, station_name, capacity, shortage_hours, shortage_days,
       typical_shortage_hour, worst_hour_start::varchar as worst_hour, worst_running_net_flow
from marts.mart_station_shortage
where shortage_hours > 0
order by shortage_rank, station_code
limit 5
```

`python -m quality.findings --query shortage_vs_net`

```sql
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
from short join net using (station_code)
```

## 3. Station cohorts (`mart_station_cohort_retention`)

**Stations that join after 2024-01 start at 55.84% member rides and reach 63.74% three months later; 96.39% of the stations already open in 2024-01 are still active in 2024-12.** The files have no rider id, so stations stand in for riders: each station code joins the cohort of its first month with a clean trip. The 2024-01 cohort is every station already running, 554 codes, and 534 of them (96.39%) are still active in 2024-12; its member share goes from 74.99% to 79.87%. The 8 later cohorts that have three months of data (21 stations) start at 55.84% member rides and are at 63.74% three months later. A cohort counts station codes, so a renamed dock shows up as one station leaving and a new one joining.

| Cohort | Stations | Active +1 month | Active +3 months | Member share, first month | Member share, +3 months |
|---|---:|---:|---:|---:|---:|
| 2024-01 | 554 | 99.82% | 99.46% | 74.99% | 74.0% |
| 2024-02 | 3 | 100.0% | 66.67% | 82.35% | 57.14% |
| 2024-03 | 2 | 100.0% | 100.0% | 75.05% | 71.92% |
| 2024-04 | 5 | 100.0% | 100.0% | 28.27% | 42.11% |
| 2024-05 | 3 | 100.0% | 100.0% | 31.18% | 51.05% |
| 2024-06 | 1 | 100.0% | 100.0% | 62.24% | 68.81% |
| 2024-07 | 4 | 100.0% | 100.0% | 80.12% | 77.21% |
| 2024-08 | 2 | 0.0% | 0.0% | 36.26% | no rides |
| 2024-09 | 1 | 100.0% | 100.0% | 76.29% | 77.1% |
| 2024-10 | 8 | 87.5% | not yet | 51.48% | not yet |
| 2024-11 | 1 | 100.0% | not yet | 28.24% | not yet |
| 2024-12 | 1 | not yet | not yet | 85.71% | not yet |

`python -m quality.findings --query cohort_triangle`

```sql
select strftime(cohort_month, '%Y-%m') as cohort,
       any_value(cohort_stations) as stations,
       max(round(100 * share_active, 2)) filter (where months_since_first = 1) as active_m1_pct,
       max(round(100 * share_active, 2)) filter (where months_since_first = 3) as active_m3_pct,
       max(round(100 * member_share, 2)) filter (where months_since_first = 0) as member_m0_pct,
       max(round(100 * member_share, 2)) filter (where months_since_first = 3) as member_m3_pct
from marts.mart_station_cohort_retention
group by cohort_month
order by cohort_month
```

`python -m quality.findings --query cohort_first_last`

```sql
select strftime(cohort_month, '%Y-%m') as cohort,
       strftime(activity_month, '%Y-%m') as last_month,
       cohort_stations, active_stations,
       round(100 * share_active, 2) as active_pct,
       round(100 * first_month_member_share, 2) as member_first_pct,
       round(100 * member_share, 2) as member_last_pct
from marts.mart_station_cohort_retention
where cohort_month = (select min(cohort_month) from marts.mart_station_cohort_retention)
qualify months_since_first = max(months_since_first) over ()
```

`python -m quality.findings --query cohort_later_mix`

```sql
select count(distinct cohort_month) as cohorts,
       sum(cohort_stations) filter (where months_since_first = 0) as stations,
       round(100 * sum(member_rides) filter (where months_since_first = 0)
                 / sum(rides) filter (where months_since_first = 0), 2) as member_m0_pct,
       round(100 * sum(member_rides) filter (where months_since_first = 3)
                 / sum(rides) filter (where months_since_first = 3), 2) as member_m3_pct
from marts.mart_station_cohort_retention
where cohort_month > (select min(cohort_month) from marts.mart_station_cohort_retention)
  and cohort_month + interval 3 month <= (select max(activity_month) from marts.mart_station_cohort_retention)
```

## 4. Seasonality and rain (`mart_daily_trips`, `mart_rain_lift`)

**Against dry days of the same month and weekday type, rain days have 37.4% fewer trips, not the 46.5% fewer a plain comparison gives.** The year averages 9,009.0 clean trips a day (3,297,278 over 366 days). The month index runs from 0.666 in 2024-01 to 1.34 in 2024-10, and the 28-day moving average from 5,889 a day (2024-01-28) to 12,218 (2024-10-24).

A plain comparison says rain days (over 2 mm, 58 days) have 46.5% fewer trips than dry days (265 days, 5,284 against 9,883). That mixes rain with season, since rain is more common in some months. Setting each rain day only against dry days of the same month and weekday type, in 14 cells holding 58 rain days, rain days have 37.4% fewer trips, so about 9.1 points of the plain gap are season. The lift is negative in 14 of the 14 cells.

By day type: 32.6% fewer trips on 37 weekday rain days and 46.6% fewer on 21 weekend rain days.

| Month | 01 | 02 | 03 | 04 | 05 | 06 | 07 | 08 | 09 | 10 | 11 | 12 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Mean daily trips | 5,997 | 6,944 | 7,895 | 8,768 | 9,339 | 9,982 | 9,933 | 10,476 | 11,040 | 12,074 | 8,624 | 6,979 |
| Month index | 0.666 | 0.771 | 0.876 | 0.973 | 1.037 | 1.108 | 1.103 | 1.163 | 1.225 | 1.34 | 0.957 | 0.775 |

`python -m quality.findings --query season_months`

```sql
select strftime(month_start, '%Y-%m') as month,
       round(any_value(month_avg_trips), 0) as avg_daily_trips,
       round(any_value(month_index), 3) as month_index
from marts.mart_daily_trips
group by month_start
order by month_start
```

`python -m quality.findings --query season_year`

```sql
select count(*) as days, sum(trips) as trips, round(avg(trips), 1) as avg_daily_trips,
       (select date_day::varchar from marts.mart_daily_trips where trips_ma28 is not null
        order by trips_ma28, date_day limit 1) as ma28_low_day,
       (select round(min(trips_ma28), 0) from marts.mart_daily_trips) as ma28_low,
       (select date_day::varchar from marts.mart_daily_trips where trips_ma28 is not null
        order by trips_ma28 desc, date_day limit 1) as ma28_high_day,
       (select round(max(trips_ma28), 0) from marts.mart_daily_trips) as ma28_high
from marts.mart_daily_trips
```

`python -m quality.findings --query rain_plain`

```sql
select count(*) filter (where weather_type = 'rain') as rain_days,
       count(*) filter (where weather_type = 'dry') as dry_days,
       round(avg(trips) filter (where weather_type = 'rain'), 0) as rain_avg,
       round(avg(trips) filter (where weather_type = 'dry'), 0) as dry_avg,
       round(100 * (avg(trips) filter (where weather_type = 'rain')
                    / avg(trips) filter (where weather_type = 'dry') - 1), 1) as plain_lift_pct
from marts.mart_daily_trips
```

`python -m quality.findings --query rain_matched`

```sql
select coalesce(day_type, 'all') as day_type,
       count(*) as cells,
       count(*) filter (where rain_lift < 0) as cells_negative,
       sum(rain_days) as rain_days,
       round(100 * (sum(rain_days * rain_avg_trips) / sum(rain_days * dry_avg_trips) - 1), 1) as matched_lift_pct
from marts.mart_rain_lift
where rain_lift is not null
group by rollup (day_type)
order by day_type nulls first
```

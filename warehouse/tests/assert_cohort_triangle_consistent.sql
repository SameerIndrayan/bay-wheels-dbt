-- every cohort is whole in its own month, the cohorts add up to every station in fct_trips, and each cell appears once
with problems as (
    select 'month 0 not whole' as problem, cohort_month::varchar as detail
    from {{ ref('mart_station_cohort_retention') }}
    where months_since_first = 0 and active_stations <> cohort_stations

    union all

    select 'cohorts do not add up', count(*)::varchar  -- counted again from fct_trips so it does not reuse the activity model
    from (select start_station_code as s from {{ ref('fct_trips') }} union select end_station_code from {{ ref('fct_trips') }}) t
    where s is not null
    having count(*) <> (select sum(cohort_stations) from (select distinct cohort_month, cohort_stations
                                                         from {{ ref('mart_station_cohort_retention') }}))

    union all

    select 'duplicate cell', cohort_month::varchar || ' +' || months_since_first::varchar
    from {{ ref('mart_station_cohort_retention') }}
    group by cohort_month, months_since_first
    having count(*) > 1

    union all

    select 'duplicate station month', station_code || ' ' || activity_month::varchar
    from {{ ref('mart_station_month_activity') }}
    group by station_code, activity_month
    having count(*) > 1

    union all

    select 'active before cohort', station_code
    from {{ ref('mart_station_month_activity') }}
    where activity_month < cohort_month
)

select * from problems

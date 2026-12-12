{{ config(
    materialized='incremental',
    incremental_strategy='append',
    on_schema_change='fail'
) }}

{% if is_incremental() and execute %}
    {% set order_check %}
        -- earlier files win a duplicate, so a new file must sort after every file already validated
        select min(s.source_file), max(t.source_file)
        from (select distinct source_file from {{ ref('stg_trips') }}) s
        cross join (select max(source_file) as source_file from {{ this }}) t
        where s.source_file not in (select distinct source_file from {{ this }})
          and s.source_file < t.source_file
    {% endset %}
    {% set early = run_query(order_check).rows[0] %}
    {% if early[0] is not none %}
        {{ exceptions.raise_compiler_error(
            "int_trips_validated: " ~ early[0] ~ " sorts before " ~ early[1] ~ " which is already validated, "
            ~ "an earlier month loaded late can change which copy of a ride id wins, run with --full-refresh") }}
    {% endif %}
{% endif %}

-- every staged trip with one flag per cleaning rule and the first rule it fails
with new_trips as (
    select *
    from {{ ref('stg_trips') }}
    {% if is_incremental() %}
    -- only files not validated yet, the earlier months are already in this table
    where source_file not in (select distinct source_file from {{ this }})
    {% endif %}
),

{% if is_incremental() %}
earlier_copies as (
    -- how many rows each new ride id already has in earlier files, only ride ids from the new files are looked up
    select t.ride_id, count(*) as n
    from {{ this }} t
    where t.ride_id in (select ride_id from new_trips)
       or (t.ride_id is null and exists (select 1 from new_trips where ride_id is null))  -- blank ids count as one group like in the full build
    group by t.ride_id
),
{% endif %}

trips as (
    select
        n.*,
        -- 1 for the first copy of a ride id, earlier files win so a repeat in a later month is the one rejected
        row_number() over (partition by n.ride_id order by n.source_file, n.started_at, n.loaded_at)
        {% if is_incremental() %}
            + coalesce(e.n, 0)  -- copies in earlier files come first, so a new row counts on from them
        {% endif %}
            as ride_id_copy
    from new_trips n
    {% if is_incremental() %}
    left join earlier_copies e on e.ride_id is not distinct from n.ride_id
    {% endif %}
),

flags as (
    select
        *,
        ride_id is null                                                   as fails_missing_ride_id,
        ride_id is not null and ride_id_copy > 1                          as fails_duplicate_ride_id,
        started_at is null or ended_at is null                            as fails_missing_timestamp,
        ended_at < started_at                                             as fails_end_before_start,
        duration_seconds > 86400                                          as fails_over_24_hours,
        duration_seconds >= 0 and duration_seconds < 60                   as fails_under_60_seconds,
        start_lat is null or start_lon is null                            as fails_missing_start_location,
        -- no end station and no end point means the bike was never returned
        end_station_code is null and (end_lat is null or end_lon is null) as fails_missing_end_location,
        not {{ in_bay_area('start_lat', 'start_lon') }}
            or not {{ in_bay_area('end_lat', 'end_lon') }}                as fails_outside_bay_area,
        start_station_code = end_station_code and duration_seconds < 120  as fails_same_station_under_2_min,
        rider_type not in ('member', 'casual') or rider_type is null      as fails_unknown_rider_type,
        bike_type not in ('classic_bike', 'electric_bike') or bike_type is null as fails_unknown_bike_type
    from trips
)

select
    *,
    -- first failing rule wins so each rejected row is counted under exactly one reason
    case
        when fails_missing_ride_id                    then 'missing_ride_id'
        when fails_duplicate_ride_id                  then 'duplicate_ride_id'
        when fails_missing_timestamp                  then 'missing_timestamp'
        when fails_end_before_start                   then 'end_before_start'
        when fails_over_24_hours                      then 'over_24_hours'
        when fails_under_60_seconds                   then 'under_60_seconds'
        when fails_missing_start_location             then 'missing_start_location'
        when fails_missing_end_location               then 'missing_end_location'
        when coalesce(fails_outside_bay_area, false)  then 'outside_bay_area'
        when coalesce(fails_same_station_under_2_min, false) then 'same_station_under_2_min'
        when fails_unknown_rider_type                 then 'unknown_rider_type'
        when fails_unknown_bike_type                  then 'unknown_bike_type'
    end as reject_reason,
    -- how many rules the row breaks, a null flag counts as not broken same as in the case above
    {% for r in reject_rules() %}coalesce(fails_{{ r }}, false)::int{{ ' + ' if not loop.last }}{% endfor %} as rules_failed,
    start_station_code is null as is_dockless_start,
    end_station_code is null   as is_dockless_end
from flags

-- every staged trip with one flag per cleaning rule and the first rule it fails
with trips as (
    select
        *,
        -- 1 for the first copy of a ride id, earlier files win so a repeat in a later month is the one rejected
        row_number() over (partition by ride_id order by source_file, started_at, loaded_at) as ride_id_copy
    from {{ ref('stg_trips') }}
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

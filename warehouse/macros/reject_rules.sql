{% macro reject_rules() -%}
    {#- the cleaning rules in the order int_trips_validated checks them, each has a fails_<rule> flag -#}
    {{ return(['missing_ride_id', 'duplicate_ride_id', 'missing_timestamp', 'end_before_start', 'over_24_hours',
               'under_60_seconds', 'missing_start_location', 'missing_end_location', 'outside_bay_area',
               'same_station_under_2_min', 'unknown_rider_type', 'unknown_bike_type']) }}
{%- endmacro %}

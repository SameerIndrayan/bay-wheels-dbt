{% macro in_bay_area(lat, lon) -%}
    {#- true when the point is inside the bay area box from dbt_project vars, null when the point is missing -#}
    ({{ lat }} between {{ var('bay_lat_min') }} and {{ var('bay_lat_max') }}
     and {{ lon }} between {{ var('bay_lon_min') }} and {{ var('bay_lon_max') }})
{%- endmacro %}

-- tiny dimension straight from the seed
select bike_type, bike_type_label, is_electric from {{ ref('bike_types') }}

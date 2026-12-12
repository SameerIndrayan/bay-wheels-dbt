-- tiny dimension straight from the seed
select rider_type, rider_type_label, description from {{ ref('rider_types') }}

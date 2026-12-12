-- impossible trip: negative, under a minute or over a day should never reach the fact table
select ride_id, duration_seconds
from {{ ref('fct_trips') }}
where duration_seconds < 60 or duration_seconds > 86400

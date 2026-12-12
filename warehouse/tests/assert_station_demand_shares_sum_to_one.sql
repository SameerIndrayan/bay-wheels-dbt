-- the shares must add to 1 and the running share must end at 1, within float error
select sum(share_of_starts) as total_share, max(cumulative_share) as last_cumulative
from {{ ref('mart_station_demand') }}
having abs(sum(share_of_starts) - 1) > 1e-9 or abs(max(cumulative_share) - 1) > 1e-9

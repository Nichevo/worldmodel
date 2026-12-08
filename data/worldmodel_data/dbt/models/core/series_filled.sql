{{ config(materialized='view') }}
-- What the app shows by default: series plus our estimates (status 'I'), each with `how` it was
-- made, and group figures with members filled (members_estimated > 0, status 'I' unless a member
-- is a projection). The app reads this as series unless the setting show_estimates is off.
select o.entity_id, o.indicator_id, o.period_start, o.freq, o.breakdown, o.variant, o.source_id, o.vintage,
    o.value, o.status, false as is_aggregate, null::double as coverage, null::integer as members_total,
    null::integer as members_reporting, null::integer as members_estimated, null::varchar as how
from {{ ref('observations') }} o
join {{ ref('vintages') }} v on v.source_id = o.source_id and v.vintage = o.vintage and v.is_latest
union all
select e.entity_id, e.indicator_id, e.period_start, e.freq, e.breakdown, e.variant, e.source_id, e.vintage,
    e.value, e.status, false, null::double, null::integer, null::integer, null::integer, {{ estimate_how('e', 'sa', 'sb') }}
from {{ ref('estimates') }} e
left join {{ ref('sources') }} sa on sa.source_id = e.source_id
left join {{ ref('sources') }} sb on sb.source_id = e.other_source
union all
select a.entity_id, a.indicator_id, a.period_start, a.freq, a.breakdown, a.variant, a.source_id, a.vintage, a.value, a.status,
    a.is_aggregate, a.coverage, a.members_total, a.members_reporting, a.members_estimated, {{ group_how('a') }}
from {{ ref('aggregates') }} a

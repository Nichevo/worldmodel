{{ config(materialized='view') }}
-- Sourced values only: the latest vintage of every source as published, plus computed
-- aggregates (from members' sourced values) for groups the source does not publish itself.
-- The build's own checks, grades and scans read this. series_filled adds our estimates.
select o.entity_id, o.indicator_id, o.period_start, o.freq, o.breakdown, o.variant, o.source_id, o.vintage,
    o.value, o.status, false as is_aggregate, null::double as coverage, null::integer as members_total,
    null::integer as members_reporting, null::integer as members_estimated, null::varchar as how
from {{ ref('observations') }} o
join {{ ref('vintages') }} v on v.source_id = o.source_id and v.vintage = o.vintage and v.is_latest
union all
select entity_id, indicator_id, period_start, freq, breakdown, variant, source_id, vintage, value_sourced, status_sourced,
    is_aggregate, coverage_sourced, members_total, members_sourced, 0, null::varchar
from {{ ref('aggregates') }}

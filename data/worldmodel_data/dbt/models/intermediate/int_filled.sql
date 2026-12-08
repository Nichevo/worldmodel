-- Our estimates used in group figures (int_aggregates adds them to the latest values):
--   * the countries' own estimates (int_estimates), and
--   * carried: a member's latest value from the first-ranked source, carried forward at most
--     3 years (never past the indicator's latest year), for group figures only.
--     It fills a year with no value of any kind from that source; never shown as the country's own.
with r1 as (
    select indicator_id, source_id from {{ ref('indicator_sources') }} where rank = 1
),
est as (
    select entity_id, indicator_id, period_start, freq, breakdown, variant, source_id, vintage, value, status
    from {{ ref('int_estimates') }}
),
own as (  -- sourced yearly values of fillable indicators from the first-ranked source, plus estimates
    select l.entity_id, l.indicator_id, l.source_id, l.vintage, year(l.period_start) as y, l.value
    from {{ ref('int_latest') }} l
    join r1 using (indicator_id, source_id)
    join {{ source('src', 'fillable') }} f on f.indicator_id = l.indicator_id
    join {{ ref('entities') }} e on e.entity_id = l.entity_id and e.type = 'country'
    where l.freq = 'A' and l.breakdown = '' and l.variant = 'central' and l.status = 'E' and isfinite(l.value)
    union all
    select entity_id, indicator_id, source_id, vintage, year(period_start), value from est
),
taken as (
    select distinct l.entity_id, l.indicator_id, year(l.period_start) as y
    from {{ ref('int_latest') }} l join r1 using (indicator_id, source_id)
    where l.freq = 'A' and l.breakdown = '' and l.variant = 'central'
),
last_year as (
    select indicator_id, max(y) as y1 from own group by 1
),
steps as (
    select o.*, lead(o.y) over (partition by o.entity_id, o.indicator_id order by o.y) as nxt, ly.y1
    from own o join last_year ly using (indicator_id)
),
carried as (
    select entity_id, indicator_id, source_id, vintage, value,
        unnest(range(y + 1, least(y + {{ var('estimate_max_carry', 3) }}, coalesce(nxt - 1, y1), y1) + 1)) as y
    from steps
    where least(y + {{ var('estimate_max_carry', 3) }}, coalesce(nxt - 1, y1), y1) > y
)
select *, false as group_only from est
union all
select c.entity_id, c.indicator_id, make_date(c.y, 1, 1), 'A', '', 'central', c.source_id, c.vintage, c.value, 'I', true
from carried c
anti join taken t on t.entity_id = c.entity_id and t.indicator_id = c.indicator_id and t.y = c.y
anti join est e on e.entity_id = c.entity_id and e.indicator_id = c.indicator_id and year(e.period_start) = c.y

{{ config(materialized='table_in_parts', parts=var('aggregate_parts', 16)) }}
-- Region and bloc values built from member countries, by each indicator's
-- aggregation rule in the catalogue. Coverage is the share of the group's
-- population (UN WPP) living in members that reported a value.
-- Prediction-interval bounds (lower80 .. upper95) are not added up: the sum of
-- countries' upper bounds is far wider than the group's own range.
-- Each group figure comes twice in one pass:
--   *_sourced  from members' sourced values only (what the series view shows), and
--   value ...  with our estimates for members too (int_filled: a country's own estimates, and
--              its latest value carried up to 3 years), shown by series_filled. A filled figure
--              needs at least one sourced member, and falls back to the sourced-only figure when
--              filled members hold over three quarters of the group's people.
--
-- Worked out in parts (macros/table_in_parts.sql), a share of the indicators and breakdowns at a
-- time: every country value is repeated for each group the country is in, and all of them at once
-- took all the memory DuckDB would use (75 GB on a 94 GB PC). A group figure is made only from
-- values of its own indicator and breakdown (plus weights and ratio parts, which every part sees),
-- so the parts put together are exactly the whole.
with members as (
    select * from {{ ref('int_active_members') }}
),
pop as (
    select entity_id, period_start, freq, value from {{ ref('int_default_values') }}
    where indicator_id = 'pop_total'
),
group_size as (
    select m.group_id, m.period_start, m.freq, count(*) as members_total, sum(p.value) as pop_total
    from members m
    left join pop p on p.entity_id = m.member_id and p.period_start = m.period_start and p.freq = m.freq
    group by all
),
needed as (  -- weights and ratio parts
    select agg_weight as indicator_id from {{ ref('indicators') }} where agg_method = 'weighted_mean'
    union select agg_numerator from {{ ref('indicators') }} where agg_method = 'ratio'
    union select agg_denominator from {{ ref('indicators') }} where agg_method = 'ratio'
),
latest as not materialized (
    select entity_id, indicator_id, period_start, freq, breakdown, variant, source_id, vintage, value, status,
        false as est
    from {{ ref('int_latest') }}
    where variant not like 'lower%' and variant not like 'upper%'
    union all
    select entity_id, indicator_id, period_start, freq, breakdown, variant, source_id, vintage, value, status,
        true as est
    from {{ ref('int_filled') }}
),
country_values as not materialized (  -- used twice, each time for one kind of indicator only
    select l.*, m.group_id, i.agg_method, i.agg_weight
    from latest l
    join {{ ref('indicators') }} i on i.indicator_id = l.indicator_id and i.agg_method in ('sum', 'weighted_mean')
    join members m on m.member_id = l.entity_id and m.period_start = l.period_start and m.freq = l.freq
    where {{ in_part('l.indicator_id', 'l.breakdown') }}
),
dv as materialized (  -- the first-ranked source's whole-country values, sourced and estimated: weights and ratio parts
    select l.*
    from latest l
    join {{ ref('indicator_sources') }} s on s.indicator_id = l.indicator_id and s.source_id = l.source_id and s.rank = 1
    where l.breakdown = '' and l.variant = 'central'
        and l.indicator_id in (select indicator_id from needed where indicator_id is not null)
),
summed as (
    select cv.group_id as entity_id, cv.indicator_id, cv.period_start, cv.freq, cv.breakdown, cv.variant,
        cv.source_id, max(cv.vintage) as vintage,
        sum(cv.value) as value, max(cv.status) as status, count(*) as members_reporting, sum(p.value) as reporting_pop,
        sum(cv.value) filter (where not cv.est) as value_sourced,
        max(cv.status) filter (where not cv.est) as status_sourced,
        count(*) filter (where not cv.est) as members_sourced,
        sum(p.value) filter (where not cv.est) as sourced_pop
    from country_values cv
    left join pop p on p.entity_id = cv.entity_id and p.period_start = cv.period_start and p.freq = cv.freq
    where cv.agg_method = 'sum'
    group by all
),
weighted as (
    select cv.group_id as entity_id, cv.indicator_id, cv.period_start, cv.freq, cv.breakdown, cv.variant,
        cv.source_id, max(cv.vintage) as vintage,
        sum(cv.value * w.value) / sum(w.value) as value,
        max(case when w.est and cv.status = 'E' then 'I' else cv.status end) as status,
        count(*) as members_reporting, sum(p.value) as reporting_pop,
        sum(cv.value * w.value) filter (where not cv.est and not w.est)
            / sum(w.value) filter (where not cv.est and not w.est) as value_sourced,
        max(cv.status) filter (where not cv.est and not w.est) as status_sourced,
        count(*) filter (where not cv.est and not w.est) as members_sourced,
        sum(p.value) filter (where not cv.est and not w.est) as sourced_pop
    from country_values cv
    join dv w on w.indicator_id = cv.agg_weight and w.entity_id = cv.entity_id
        and w.period_start = cv.period_start and w.freq = cv.freq
    left join pop p on p.entity_id = cv.entity_id and p.period_start = cv.period_start and p.freq = cv.freq
    where cv.agg_method = 'weighted_mean' and cv.breakdown = '' and w.value > 0
    group by all
),
ratio as (
    select m.group_id as entity_id, i.indicator_id, n.period_start, n.freq, '' as breakdown, 'central' as variant,
        s.source_id, max(n.vintage) as vintage,
        sum(n.value) / nullif(sum(d.value), 0) * any_value(i.agg_multiplier) as value,
        max(case when (n.est or d.est) and greatest(n.status, d.status) = 'E' then 'I'
                 else greatest(n.status, d.status) end) as status,
        count(*) as members_reporting, sum(p.value) as reporting_pop,
        sum(n.value) filter (where not n.est and not d.est)
            / nullif(sum(d.value) filter (where not n.est and not d.est), 0) * any_value(i.agg_multiplier) as value_sourced,
        greatest(max(n.status) filter (where not n.est and not d.est),
                 max(d.status) filter (where not n.est and not d.est)) as status_sourced,
        count(*) filter (where not n.est and not d.est) as members_sourced,
        sum(p.value) filter (where not n.est and not d.est) as sourced_pop
    from {{ ref('indicators') }} i
    join {{ ref('indicator_sources') }} s on s.indicator_id = i.indicator_id and s.rank = 1
    join dv n on n.indicator_id = i.agg_numerator
    join dv d on d.indicator_id = i.agg_denominator and d.entity_id = n.entity_id
        and d.period_start = n.period_start and d.freq = n.freq
    join members m on m.member_id = n.entity_id and m.period_start = n.period_start and m.freq = n.freq
    left join pop p on p.entity_id = n.entity_id and p.period_start = n.period_start and p.freq = n.freq
    where i.agg_method = 'ratio' and {{ in_part('i.indicator_id', "''") }}
    group by m.group_id, i.indicator_id, n.period_start, n.freq, s.source_id, i.agg_multiplier
),
combined as (
    select * from summed
    union all select * from weighted
    union all select * from ratio
),
judged as (
    select c.*, g.members_total, g.pop_total,
        c.members_reporting > c.members_sourced
            and coalesce((c.reporting_pop - coalesce(c.sourced_pop, 0)) / nullif(g.pop_total, 0),
                         (c.members_reporting - c.members_sourced) / g.members_total)
                <= {{ var('estimate_max_filled_share', 0.75) }} as filled
    from combined c
    join group_size g on g.group_id = c.entity_id and g.period_start = c.period_start and g.freq = c.freq
    where c.value_sourced is not null and isfinite(c.value_sourced)
)
select entity_id, indicator_id, period_start, freq, breakdown, variant, source_id, vintage,
    case when filled and isfinite(value) then value else value_sourced end as value,
    case when filled and isfinite(value) then status else status_sourced end as status,
    case when filled and isfinite(value) then coalesce(reporting_pop / nullif(pop_total, 0), members_reporting / members_total)
         else coalesce(sourced_pop / nullif(pop_total, 0), members_sourced / members_total) end as coverage,
    members_total::integer as members_total,
    (case when filled and isfinite(value) then members_reporting else members_sourced end)::integer as members_reporting,
    (case when filled and isfinite(value) then members_reporting - members_sourced else 0 end)::integer as members_estimated,
    value_sourced, status_sourced,
    coalesce(sourced_pop / nullif(pop_total, 0), members_sourced / members_total) as coverage_sourced,
    members_sourced::integer as members_sourced
from judged

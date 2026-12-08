-- Our estimates for countries' missing years (rules in worldmodel_contract/estimates.py):
--   between        a straight line between two sourced years of the first-ranked source, at most
--                  10 years apart; never before the first sourced year or after the last
--   second_source  another source's change from the nearest year both have (at most 5 years
--                  away), applied to the first-ranked source's value that year, when the two
--                  overlap in 5+ years with a steady ratio; wins over between
-- Only yearly, central, whole-country figures of indicators listed in src.fillable, and only
-- where the first-ranked source has no value of any kind for that year: a sourced value always wins.
-- Values outside the indicator's bounds are left out.
with r1 as (
    select indicator_id, source_id from {{ ref('indicator_sources') }} where rank = 1
),
ok as (
    select i.indicator_id, i.bound_min, i.bound_max
    from {{ ref('indicators') }} i
    join {{ source('src', 'fillable') }} f on f.indicator_id = i.indicator_id
),
countries as (
    select entity_id from {{ ref('entities') }} where type = 'country'
),
yearly as (
    select l.entity_id, l.indicator_id, l.source_id, l.vintage, year(l.period_start) as y, l.value, l.status
    from {{ ref('int_latest') }} l
    join ok using (indicator_id)
    join countries using (entity_id)
    where l.freq = 'A' and l.breakdown = '' and l.variant = 'central' and isfinite(l.value)
),
taken as (  -- every year the first-ranked source has, projections included
    select distinct y.entity_id, y.indicator_id, y.y from yearly y join r1 using (indicator_id, source_id)
),
base as (
    select y.* from yearly y join r1 using (indicator_id, source_id)
    where y.status = 'E'
    qualify row_number() over (partition by y.entity_id, y.indicator_id, y.y order by y.value) = 1
),
pairs as (
    select *, lead(y) over w as y1, lead(value) over w as v1
    from base
    window w as (partition by entity_id, indicator_id order by y)
),
gaps as (
    select entity_id, indicator_id, source_id, vintage, y as y0, value as v0, y1, v1,
        unnest(range(y + 1, y1)) as y
    from pairs
    where y1 - y between 2 and {{ var('estimate_max_gap', 10) }}
),
between_fill as (
    select entity_id, indicator_id, source_id, vintage, y,
        v0 + (v1 - v0) * (y - y0) / (y1 - y0) as value,
        'between' as method, y0 as from_year, v0 as from_value, y1 as to_year, v1 as to_value,
        null::varchar as other_source, null::double as other_change
    from gaps
),
others as (
    select y.entity_id, y.indicator_id, y.source_id, s.rank, y.y, y.value
    from yearly y
    join {{ ref('indicator_sources') }} s on s.indicator_id = y.indicator_id and s.source_id = y.source_id and s.rank > 1
    where y.status = 'E' and y.value > 0
    qualify row_number() over (partition by y.entity_id, y.indicator_id, y.source_id, y.y order by y.value) = 1
),
overlap as (
    select o.entity_id, o.indicator_id, o.source_id, o.rank, o.y, b.source_id as main_source, b.vintage,
        b.value as a, o.value as b, ln(b.value / o.value) as lr
    from others o
    join base b on b.entity_id = o.entity_id and b.indicator_id = o.indicator_id and b.y = o.y
    where b.value > 0
),
steady as (
    select entity_id, indicator_id, source_id
    from overlap
    group by all
    having count(*) >= {{ var('estimate_min_overlap', 5) }} and stddev_samp(lr) <= {{ var('estimate_max_ratio_sd', 0.03) }}
),
targets as (
    select o.* from others o
    semi join steady s on s.entity_id = o.entity_id and s.indicator_id = o.indicator_id and s.source_id = o.source_id
    anti join taken t on t.entity_id = o.entity_id and t.indicator_id = o.indicator_id and t.y = o.y
),
second_fill as (
    select t.entity_id, t.indicator_id, ov.main_source as source_id, ov.vintage, t.y,
        ov.a * t.value / ov.b as value,
        'second_source' as method, ov.y as from_year, ov.a as from_value, null::integer as to_year, null::double as to_value,
        t.source_id as other_source, t.value / ov.b - 1 as other_change
    from targets t
    join overlap ov on ov.entity_id = t.entity_id and ov.indicator_id = t.indicator_id and ov.source_id = t.source_id
        and abs(ov.y - t.y) <= {{ var('estimate_max_anchor', 5) }}
    qualify row_number() over (partition by t.entity_id, t.indicator_id, t.y order by t.rank, abs(ov.y - t.y), ov.y) = 1
),
both_kinds as (
    select * from second_fill
    union all
    select b.* from between_fill b
    anti join second_fill s on s.entity_id = b.entity_id and s.indicator_id = b.indicator_id and s.y = b.y
)
select k.entity_id, k.indicator_id, make_date(k.y, 1, 1) as period_start, 'A' as freq, '' as breakdown,
    'central' as variant, k.source_id, k.vintage, k.value, 'I' as status,
    k.method, k.from_year, k.from_value, k.to_year, k.to_value, k.other_source, k.other_change
from both_kinds k
join ok using (indicator_id)
anti join taken t on t.entity_id = k.entity_id and t.indicator_id = k.indicator_id and t.y = k.y
where isfinite(k.value) and k.value between ok.bound_min and ok.bound_max

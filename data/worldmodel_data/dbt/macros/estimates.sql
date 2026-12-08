{# A number for a sentence: 1,234,568 / 123.4 / 34.7 / 0.00123. #}
{% macro fmt_num(x) %}(case when abs({{ x }}) >= 1000 then format('{:,.0f}', {{ x }})
    when abs({{ x }}) >= 100 then printf('%.1f', {{ x }}) else printf('%.3g', {{ x }}) end){% endmacro %}

{# How one of our estimates was made, in a sentence for tooltips and tables. `e` is an
   estimates row, `a` its source and `b` the other source (sources rows, left joined). #}
{% macro estimate_how(e, a, b) %}(case {{ e }}.method
    when 'between' then printf('Our estimate: a straight line between the %d value (%s) and the %d value (%s) from %s.',
        {{ e }}.from_year, {{ fmt_num(e ~ '.from_value') }}, {{ e }}.to_year, {{ fmt_num(e ~ '.to_value') }},
        coalesce({{ a }}.short_name, {{ e }}.source_id))
    when 'second_source' then printf('Our estimate: %s''s %d value (%s) moved by %s''s change from %d to %d (%s%%).',
        coalesce({{ a }}.short_name, {{ e }}.source_id), {{ e }}.from_year, {{ fmt_num(e ~ '.from_value') }},
        coalesce({{ b }}.short_name, {{ e }}.other_source), {{ e }}.from_year, year({{ e }}.period_start),
        printf('%+.1f', 100 * {{ e }}.other_change))
    end){% endmacro %}

{# How a group figure with filled members was made. `a` is an aggregates row. #}
{% macro group_how(a) %}(case when {{ a }}.members_estimated > 0 then
    printf('Includes our estimates for %d of its %d members (%d%% of its people): their own estimates or latest values up to 3 years old. From reported figures alone: %s.',
        {{ a }}.members_estimated, {{ a }}.members_total,
        round(100 * greatest({{ a }}.coverage - coalesce({{ a }}.coverage_sourced, 0), 0))::integer,
        {{ fmt_num(a ~ '.value_sourced') }})
    end){% endmacro %}

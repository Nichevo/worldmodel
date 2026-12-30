{# A table filled a part at a time, so a model that needs too much memory in one go needs only a
   share of it. The model says which rows belong to a part with in_part(), on columns every row
   of one result is made from; `parts` in its config is how many. Same result as a plain table. #}
{% macro in_part(col, col2) -%}
    hash({{ col }}, {{ col2 }}) % {{ config.get('parts', 1) }} = __part__
{%- endmacro %}

{% materialization table_in_parts, adapter="duckdb", supported_languages=['sql'] %}
  {%- set target_relation = this.incorporate(type='table') -%}
  {{ drop_relation_if_exists(load_cached_relation(this)) }}
  {{ run_hooks(pre_hooks, inside_transaction=False) }}
  {{ run_hooks(pre_hooks, inside_transaction=True) }}
  {% call statement('main') -%}
    {{ create_table_as(False, target_relation, compiled_code.replace('__part__', '0'), 'sql') }}
  {%- endcall %}
  {% for n in range(1, config.get('parts', 1) | int) %}
    {% call statement('part_' ~ n) -%}
      insert into {{ target_relation }} {{ compiled_code.replace('__part__', n | string) }}
    {%- endcall %}
  {% endfor %}
  {{ run_hooks(post_hooks, inside_transaction=True) }}
  {{ adapter.commit() }}
  {{ run_hooks(post_hooks, inside_transaction=False) }}
  {{ return({'relations': [target_relation]}) }}
{% endmaterialization %}

{#-
  Use the model's custom schema VERBATIM instead of dbt's default
  `<target.schema>_<custom>` concatenation.

  This is not cosmetic. sql/ddl/001_create_schemas.sql creates meta / bronze /
  silver / gold, and dq/engine.py writes gold.fct_data_quality and
  gold.quarantine_trip into them. With dbt's default naming, the marts would land
  in `main_gold` and the repo would have two different schemas both meaning "gold"
  — the accounting invariant
      count(fct_trip) + count(quarantine_trip) == count(silver)
  would then be comparing tables from two different namespaces, which is exactly
  the kind of quiet mismatch that makes an invariant decorative.
-#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}

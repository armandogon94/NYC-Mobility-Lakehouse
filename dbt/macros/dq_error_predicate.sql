{#-
  GENERATED FILE. Do not edit by hand.
  Written by dq/engine.py::write_error_predicate_macro from dq/rules.py.
  Regenerate with `make dq`. tests/dq/test_engine.py asserts it is current.

  This macro is TRUE for a row that passes every ERROR-severity rule. It is
  the single definition of the quarantine boundary: the DQ fact table and
  dbt's staging model both use it, so they cannot drift apart.
-#}
{% macro dq_error_predicate() %}
  (
    CASE service
      WHEN 'yellow' THEN ((pickup_ts IS NOT NULL AND date_trunc('month', pickup_ts) = make_date(year, month, 1)) AND (pickup_ts IS NOT NULL AND dropoff_ts IS NOT NULL AND dropoff_ts > pickup_ts) AND (pu_location_id BETWEEN 1 AND 265) AND (do_location_id BETWEEN 1 AND 265) AND (cbd_congestion_fee IS NULL OR cbd_congestion_fee = 0 OR pickup_ts >= DATE '2025-01-05') AND (service IN ('yellow', 'green', 'fhvhv')) AND (_trip_id_group_size = 1) AND (CASE service WHEN 'fhvhv' THEN passenger_count IS NULL ELSE driver_pay IS NULL END))
      WHEN 'green' THEN ((pickup_ts IS NOT NULL AND date_trunc('month', pickup_ts) = make_date(year, month, 1)) AND (pickup_ts IS NOT NULL AND dropoff_ts IS NOT NULL AND dropoff_ts > pickup_ts) AND (pu_location_id BETWEEN 1 AND 265) AND (do_location_id BETWEEN 1 AND 265) AND (cbd_congestion_fee IS NULL OR cbd_congestion_fee = 0 OR pickup_ts >= DATE '2025-01-05') AND (service IN ('yellow', 'green', 'fhvhv')) AND (_trip_id_group_size = 1) AND (CASE service WHEN 'fhvhv' THEN passenger_count IS NULL ELSE driver_pay IS NULL END))
      WHEN 'fhvhv' THEN ((pickup_ts IS NOT NULL AND date_trunc('month', pickup_ts) = make_date(year, month, 1)) AND (pickup_ts IS NOT NULL AND dropoff_ts IS NOT NULL AND dropoff_ts > pickup_ts) AND (pu_location_id BETWEEN 1 AND 265) AND (do_location_id BETWEEN 1 AND 265) AND (cbd_congestion_fee IS NULL OR cbd_congestion_fee = 0 OR pickup_ts >= DATE '2025-01-05') AND (service IN ('yellow', 'green', 'fhvhv')) AND (_trip_id_group_size = 1) AND (CASE service WHEN 'fhvhv' THEN passenger_count IS NULL ELSE driver_pay IS NULL END))
      ELSE false
    END
  )
{% endmacro %}

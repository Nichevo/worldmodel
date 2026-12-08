-- Our estimates for countries' missing years: status 'I', with how each was made (method,
-- the years and values it came from, the other source). Rules in worldmodel_contract/estimates.py;
-- see int_estimates. Never over a sourced value. Shown by series_filled, not by series.
select * from {{ ref('int_estimates') }}
order by indicator_id, entity_id, period_start

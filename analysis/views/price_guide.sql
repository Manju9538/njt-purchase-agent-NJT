-- Weekly price guide per configuration: what traders asked, cash per piece, against NJT's target.
-- Only prices traders stated themselves (nothing assumed, nothing NJT named first): price_observations.
CREATE OR REPLACE VIEW price_guide AS
SELECT
  date_trunc('week', CAST("date" AS DATE)) AS week,
  "key",
  count(*) AS quotes,
  count(DISTINCT trader) AS traders,
  min(comparable_price_inr) AS low,
  approx_percentile(comparable_price_inr, 0.25) AS p25,
  approx_percentile(comparable_price_inr, 0.5) AS median,
  approx_percentile(comparable_price_inr, 0.75) AS p75,
  max(comparable_price_inr) AS high,
  approx_percentile(target_inr, 0.5) AS median_target,
  approx_percentile(comparable_price_inr / target_inr, 0.5) AS median_ratio_to_target,
  sum(CASE WHEN "condition" = 'grade_a' THEN 1 ELSE 0 END) AS grade_a_quotes,
  sum(CASE WHEN "condition" = 'as_is' THEN 1 ELSE 0 END) AS as_is_quotes
FROM price_observations
WHERE "key" IS NOT NULL
GROUP BY 1, 2;

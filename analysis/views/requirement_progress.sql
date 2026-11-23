-- Per To Purchase line: offers, units, the best price against target, the first offer, units now Winning.
-- (Named requirement_progress: requirement_fill is the daily table it reads.)
CREATE OR REPLACE VIEW requirement_progress AS
WITH latest AS (
  SELECT req_id, max("date") AS last_date FROM requirements GROUP BY req_id
),
req AS (
  SELECT r.req_id, r.type, r.qty, r.priority, r.price_band
  FROM requirements r JOIN latest l ON r.req_id = l.req_id AND r."date" = l.last_date
)
SELECT
  f.req_id,
  max(req.type) AS type,
  max(req.qty) AS qty_needed,
  max(CASE WHEN req.priority THEN 1 ELSE 0 END) AS priority,
  max(req.price_band) AS price_band,
  count(*) AS days_listed,
  sum(f.offers) AS offers,
  sum(f.units) AS units,
  min(f.best_ratio) AS best_ratio,
  min(f.best_price_inr) AS best_price_inr,
  min(f.first_offer_at) AS first_offer_at,
  max(f.winning_units) AS winning_units
FROM requirement_fill f
LEFT JOIN req ON req.req_id = f.req_id
GROUP BY f.req_id;

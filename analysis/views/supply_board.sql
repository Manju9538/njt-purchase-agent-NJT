-- What is on offer each week, per configuration and grade: offers, units, how many traders, how many lots.
-- One row per offer thread (its versions collapsed), counted in the week it was first offered.
CREATE OR REPLACE VIEW supply_board AS
WITH threads AS (
  SELECT
    thread_id,
    max(chat_id) AS chat_id,
    max("key") AS "key",
    max("condition") AS "condition",
    max(qty) AS qty,
    max(CASE WHEN lot THEN 1 ELSE 0 END) AS lot,
    min("date") AS first_date
  FROM offers
  GROUP BY thread_id
)
SELECT
  date_trunc('week', CAST(first_date AS DATE)) AS week,
  "key",
  "condition",
  count(*) AS offers,
  sum(coalesce(qty, 0)) AS units,
  count(DISTINCT chat_id) AS suppliers,
  sum(lot) AS lots
FROM threads
WHERE "key" IS NOT NULL
GROUP BY 1, 2, 3;

-- Per trader: how active and quick they are, what they offer, how their offers end.
CREATE OR REPLACE VIEW trader_scorecard AS
WITH days AS (
  SELECT
    chat_id,
    count(*) AS active_days,
    min("date") AS first_day,
    max("date") AS last_day,
    sum(messages_in) AS messages_in,
    sum(offers) AS offers,
    sum(units) AS units,
    approx_percentile(median_reply_seconds, 0.5) AS typical_reply_seconds,
    sum(person_touches) AS person_touches
  FROM traders_daily
  GROUP BY chat_id
),
deals AS (
  SELECT
    chat_id,
    count(*) AS threads,
    sum(CASE WHEN status = 'winning_pending_confirmation' THEN 1 ELSE 0 END) AS winning,
    sum(CASE WHEN status = 'lost' THEN 1 ELSE 0 END) AS lost,
    sum(CASE WHEN status IN ('escalated', 'human_handling') THEN 1 ELSE 0 END) AS with_a_person,
    approx_percentile(final_price_inr / target_inr, 0.5) AS median_final_ratio,
    avg(counters) AS avg_counters
  FROM negotiations
  GROUP BY chat_id
)
SELECT
  d.chat_id, d.active_days, d.first_day, d.last_day, d.messages_in, d.offers, d.units, d.typical_reply_seconds,
  d.person_touches, deals.threads, deals.winning, deals.lost, deals.with_a_person, deals.median_final_ratio,
  deals.avg_counters
FROM days d
LEFT JOIN deals ON deals.chat_id = d.chat_id;

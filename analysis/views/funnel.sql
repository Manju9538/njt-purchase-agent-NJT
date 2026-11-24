-- Each week, from the requirement message to an outcome: sent, delivered, seen, replied, offers, priced, Winning,
-- bought (a buyer marked it on the Winning tab), Lost, with a person. Offers count in the week their thread began.
CREATE OR REPLACE VIEW funnel AS
WITH p AS (
  SELECT
    date_trunc('week', CAST("date" AS DATE)) AS week,
    count(*) AS pushes,
    sum(CASE WHEN sent_at IS NOT NULL THEN 1 ELSE 0 END) AS sent,
    sum(CASE WHEN delivered_at IS NOT NULL THEN 1 ELSE 0 END) AS delivered,
    sum(CASE WHEN read_at IS NOT NULL THEN 1 ELSE 0 END) AS seen,
    sum(CASE WHEN replied_at IS NOT NULL THEN 1 ELSE 0 END) AS replied,
    sum(offers_within_24h) AS offers_after_push
  FROM pushes
  GROUP BY 1
),
n AS (
  SELECT
    date_trunc('week', CAST("date" AS DATE)) AS week,
    count(*) AS offers,
    sum(CASE WHEN target_inr IS NOT NULL THEN 1 ELSE 0 END) AS priced,
    sum(CASE WHEN status = 'winning_pending_confirmation' THEN 1 ELSE 0 END) AS winning,
    sum(CASE WHEN status = 'lost' THEN 1 ELSE 0 END) AS lost,
    sum(CASE WHEN status IN ('escalated', 'human_handling') THEN 1 ELSE 0 END) AS with_a_person,
    sum(CASE WHEN lower(buyer_status) = 'bought' THEN 1 ELSE 0 END) AS bought
  FROM negotiations
  GROUP BY 1
)
SELECT
  coalesce(p.week, n.week) AS week,
  p.pushes, p.sent, p.delivered, p.seen, p.replied, p.offers_after_push,
  n.offers, n.priced, n.winning, n.bought, n.lost, n.with_a_person
FROM p
FULL OUTER JOIN n ON p.week = n.week;

-- The week in one row: volume, offers and how they ended, price quotes, coverage, how much the agent did alone,
-- people's work, AI cost and requirement messages sent.
CREATE OR REPLACE VIEW weekly_digest AS
SELECT
  date_trunc('week', CAST("date" AS DATE)) AS week,
  count(*) AS days,
  sum(messages_in) AS messages_in,
  sum(messages_out) AS messages_out,
  max(traders_active) AS busiest_day_traders,
  sum(offers_new) AS offers,
  sum(winning) AS winning,
  sum(bought) AS bought,
  sum(lost) AS lost,
  sum(escalated) AS with_a_person,
  sum(price_observations) AS price_quotes,
  avg(coverage) AS coverage,
  avg(agent_only_share) AS agent_only_share,
  sum(approvals) AS approvals,
  sum(edits) AS edits,
  sum(takeovers) AS takeovers,
  sum(llm_cost_usd) AS llm_cost_usd,
  sum(pushes_sent) AS pushes_sent
FROM daily_metrics
GROUP BY 1;

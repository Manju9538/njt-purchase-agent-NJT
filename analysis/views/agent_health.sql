-- The agent, day by day: coverage, chats handled with no person, escalations, buyers' approvals and edits,
-- takeovers, AI calls (count, cost, failures, speed) and how long a message takes to handle and answer.
CREATE OR REPLACE VIEW agent_health AS
WITH llm AS (
  SELECT
    "date",
    count(*) AS calls,
    sum(coalesce(cost_usd, 0)) AS cost_usd,
    sum(CASE WHEN status IN ('ok', 'cache_hit') THEN 0 ELSE 1 END) AS failed_calls,
    approx_percentile(seconds, 0.5) AS median_call_seconds
  FROM llm_usage
  GROUP BY "date"
),
t AS (
  SELECT
    "date",
    approx_percentile(handled_seconds, 0.5) AS median_handle_seconds,
    approx_percentile(first_reply_seconds, 0.5) AS median_first_reply_seconds
  FROM agent_timings
  GROUP BY "date"
)
SELECT
  m."date", m.coverage, m.agent_only_share, m.escalated, m.approvals, m.edits, m.takeovers,
  llm.calls AS llm_calls, llm.cost_usd AS llm_cost_usd, llm.failed_calls, llm.median_call_seconds,
  t.median_handle_seconds, t.median_first_reply_seconds
FROM daily_metrics m
LEFT JOIN llm ON llm."date" = m."date"
LEFT JOIN t ON t."date" = m."date";

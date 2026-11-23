-- How traders and the agent write, each week: messages by direction, format (text, pdf, photo, voice …) and
-- language (a rough label), their length, forwards, and how fast the agent answers.
CREATE OR REPLACE VIEW communication AS
SELECT
  date_trunc('week', CAST("date" AS DATE)) AS week,
  direction,
  "format",
  "language",
  count(*) AS messages,
  avg("length") AS avg_length,
  sum(CASE WHEN forwarded THEN 1 ELSE 0 END) AS forwarded,
  approx_percentile(agent_reply_seconds, 0.5) AS median_agent_reply_seconds
FROM messages
GROUP BY 1, 2, 3, 4;

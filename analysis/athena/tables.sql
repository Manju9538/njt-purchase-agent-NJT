-- The daily tables in Athena (generated: python -m purchase_agent.njt.shaping --sql athena).
-- Replace BUCKET with the capture bucket's name. Partition projection: no crawler, no MSCK REPAIR.

CREATE EXTERNAL TABLE IF NOT EXISTS messages (
  `message_id` string,
  `chat_id` string,
  `type` string,
  `direction` string,
  `sender_role` string,
  `msg_type` string,
  `format` string,
  `language` string,
  `length` int,
  `words` int,
  `sent_at` string,
  `hour` int,
  `weekday` string,
  `forwarded` boolean,
  `reply_to` string,
  `delivered_at` string,
  `read_at` string,
  `failed` boolean,
  `agent_reply_seconds` double,
  `trader_id` string
)
PARTITIONED BY (`date` string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://BUCKET/shaped/v1/messages/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.date.type' = 'date',
  'projection.date.format' = 'yyyy-MM-dd',
  'projection.date.range' = '2026-11-12,NOW',
  'projection.date.interval' = '1',
  'projection.date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://BUCKET/shaped/v1/messages/date=${date}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS offers (
  `offer_id` string,
  `thread_id` string,
  `chat_id` string,
  `at` string,
  `record_id` string,
  `message_id` string,
  `status` string,
  `outcome` string,
  `tab` string,
  `key` string,
  `brand` string,
  `family` string,
  `family_written` boolean,
  `model` string,
  `cpu_tier` string,
  `cpu_gen` int,
  `ram_gb` double,
  `storage_gb` double,
  `condition` string,
  `sources` map<string,string>,
  `their_price_inr` double,
  `comparable_price_inr` double,
  `qty` int,
  `gst_terms` string,
  `location` string,
  `target_inr` double,
  `ratio` double,
  `counters` int,
  `last_counter_inr` double,
  `price_first` boolean,
  `requirement_ids` string,
  `lot` boolean,
  `attachment_kind` string,
  `received_at` string,
  `flags` string,
  `trader_id` string
)
PARTITIONED BY (`date` string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://BUCKET/shaped/v1/offers/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.date.type' = 'date',
  'projection.date.format' = 'yyyy-MM-dd',
  'projection.date.range' = '2026-11-12,NOW',
  'projection.date.interval' = '1',
  'projection.date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://BUCKET/shaped/v1/offers/date=${date}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS price_observations (
  `key` string,
  `comparable_price_inr` double,
  `their_price_inr` double,
  `gst_terms` string,
  `condition` string,
  `qty` int,
  `trader` string,
  `at` string,
  `source_kind` string,
  `our_counter_inr` double,
  `target_inr` double,
  `record_id` string,
  `thread_id` string,
  `trader_id` string
)
PARTITIONED BY (`date` string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://BUCKET/shaped/v1/price_observations/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.date.type' = 'date',
  'projection.date.format' = 'yyyy-MM-dd',
  'projection.date.range' = '2026-11-12,NOW',
  'projection.date.interval' = '1',
  'projection.date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://BUCKET/shaped/v1/price_observations/date=${date}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS negotiations (
  `thread_id` string,
  `chat_id` string,
  `key` string,
  `first_price_inr` double,
  `final_price_inr` double,
  `trader_prices` int,
  `our_counters_inr` array<double>,
  `counters` int,
  `asks` int,
  `best_price_requests` int,
  `price_first` boolean,
  `target_inr` double,
  `started_at` string,
  `ended_at` string,
  `hours` double,
  `status` string,
  `outcome` string,
  `lost_reason` string,
  `versions` int,
  `agreed_price_inr` double,
  `buyer_status` string,
  `buyer_status_at` string,
  `trader_id` string
)
PARTITIONED BY (`date` string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://BUCKET/shaped/v1/negotiations/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.date.type' = 'date',
  'projection.date.format' = 'yyyy-MM-dd',
  'projection.date.range' = '2026-11-12,NOW',
  'projection.date.interval' = '1',
  'projection.date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://BUCKET/shaped/v1/negotiations/date=${date}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS requirements (
  `req_id` string,
  `type` string,
  `device` string,
  `item_group` string,
  `brands` array<string>,
  `models` array<string>,
  `processors` array<string>,
  `qty` double,
  `price_band` string,
  `priority` boolean,
  `created_at` string,
  `version` string
)
PARTITIONED BY (`date` string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://BUCKET/shaped/v1/requirements/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.date.type' = 'date',
  'projection.date.format' = 'yyyy-MM-dd',
  'projection.date.range' = '2026-11-12,NOW',
  'projection.date.interval' = '1',
  'projection.date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://BUCKET/shaped/v1/requirements/date=${date}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS requirement_fill (
  `req_id` string,
  `offers` int,
  `units` int,
  `best_ratio` double,
  `best_price_inr` double,
  `first_offer_at` string,
  `winning_units` int
)
PARTITIONED BY (`date` string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://BUCKET/shaped/v1/requirement_fill/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.date.type' = 'date',
  'projection.date.format' = 'yyyy-MM-dd',
  'projection.date.range' = '2026-11-12,NOW',
  'projection.date.interval' = '1',
  'projection.date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://BUCKET/shaped/v1/requirement_fill/date=${date}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS pushes (
  `push_id` string,
  `chat_id` string,
  `template` string,
  `category` string,
  `lines` int,
  `status` string,
  `sent_at` string,
  `delivered_at` string,
  `read_at` string,
  `replied_at` string,
  `offers_within_24h` int,
  `cost_inr` double,
  `trader_id` string
)
PARTITIONED BY (`date` string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://BUCKET/shaped/v1/pushes/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.date.type' = 'date',
  'projection.date.format' = 'yyyy-MM-dd',
  'projection.date.range' = '2026-11-12,NOW',
  'projection.date.interval' = '1',
  'projection.date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://BUCKET/shaped/v1/pushes/date=${date}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS traders_daily (
  `chat_id` string,
  `messages_in` int,
  `messages_out` int,
  `buyer_messages` int,
  `median_reply_seconds` double,
  `offers` int,
  `units` int,
  `outcomes` map<string,int>,
  `person_touches` int,
  `trader_id` string
)
PARTITIONED BY (`date` string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://BUCKET/shaped/v1/traders_daily/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.date.type' = 'date',
  'projection.date.format' = 'yyyy-MM-dd',
  'projection.date.range' = '2026-11-12,NOW',
  'projection.date.interval' = '1',
  'projection.date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://BUCKET/shaped/v1/traders_daily/date=${date}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS conversations (
  `chat_id` string,
  `agent_only` boolean,
  `question_rounds` int,
  `re_asks` int,
  `escalations` int,
  `takeovers` int,
  `drafts_for_a_buyer` int,
  `trader_id` string
)
PARTITIONED BY (`date` string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://BUCKET/shaped/v1/conversations/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.date.type' = 'date',
  'projection.date.format' = 'yyyy-MM-dd',
  'projection.date.range' = '2026-11-12,NOW',
  'projection.date.interval' = '1',
  'projection.date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://BUCKET/shaped/v1/conversations/date=${date}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS human_actions (
  `at` string,
  `kind` string,
  `tab` string,
  `row_key` string,
  `column_name` string,
  `chat_id` string,
  `who` string,
  `seconds_after_draft` double,
  `trader_id` string
)
PARTITIONED BY (`date` string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://BUCKET/shaped/v1/human_actions/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.date.type' = 'date',
  'projection.date.format' = 'yyyy-MM-dd',
  'projection.date.range' = '2026-11-12,NOW',
  'projection.date.interval' = '1',
  'projection.date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://BUCKET/shaped/v1/human_actions/date=${date}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS llm_usage (
  `at` string,
  `chat_id` string,
  `message_id` string,
  `purpose` string,
  `model` string,
  `prompt_version` string,
  `status` string,
  `input_tokens` int,
  `cached_input_tokens` int,
  `cache_write_tokens` int,
  `output_tokens` int,
  `reasoning_tokens` int,
  `cost_usd` double,
  `seconds` double,
  `cache_hit` boolean,
  `backfilled` boolean,
  `trader_id` string
)
PARTITIONED BY (`date` string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://BUCKET/shaped/v1/llm_usage/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.date.type' = 'date',
  'projection.date.format' = 'yyyy-MM-dd',
  'projection.date.range' = '2026-11-12,NOW',
  'projection.date.interval' = '1',
  'projection.date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://BUCKET/shaped/v1/llm_usage/date=${date}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS agent_timings (
  `message_id` string,
  `chat_id` string,
  `at` string,
  `handled_seconds` double,
  `llm_seconds` double,
  `first_reply_seconds` double,
  `quiet_waited_seconds` double,
  `trader_id` string
)
PARTITIONED BY (`date` string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://BUCKET/shaped/v1/agent_timings/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.date.type' = 'date',
  'projection.date.format' = 'yyyy-MM-dd',
  'projection.date.range' = '2026-11-12,NOW',
  'projection.date.interval' = '1',
  'projection.date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://BUCKET/shaped/v1/agent_timings/date=${date}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS reply_timings (
  `reply_id` string,
  `chat_id` string,
  `at` string,
  `action` string,
  `mode` string,
  `trader_at` string,
  `made_at` string,
  `waited_for` string,
  `held` array<string>,
  `reply_seconds` double,
  `made_seconds` double,
  `sent_after_made_seconds` double,
  `attempts` int,
  `trader_id` string
)
PARTITIONED BY (`date` string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://BUCKET/shaped/v1/reply_timings/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.date.type' = 'date',
  'projection.date.format' = 'yyyy-MM-dd',
  'projection.date.range' = '2026-11-12,NOW',
  'projection.date.interval' = '1',
  'projection.date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://BUCKET/shaped/v1/reply_timings/date=${date}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS daily_metrics (
  `messages_in` int,
  `messages_out` int,
  `traders_active` int,
  `coverage` double,
  `offers_new` int,
  `offer_versions` int,
  `offers_priced` int,
  `winning` int,
  `lost` int,
  `escalated` int,
  `bought` int,
  `price_observations` int,
  `agent_only_share` double,
  `approvals` int,
  `edits` int,
  `takeovers` int,
  `llm_calls` int,
  `llm_cost_usd` double,
  `pushes_sent` int,
  `median_first_reply_seconds` double
)
PARTITIONED BY (`date` string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://BUCKET/shaped/v1/daily_metrics/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.date.type' = 'date',
  'projection.date.format' = 'yyyy-MM-dd',
  'projection.date.range' = '2026-11-12,NOW',
  'projection.date.interval' = '1',
  'projection.date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://BUCKET/shaped/v1/daily_metrics/date=${date}/'
);


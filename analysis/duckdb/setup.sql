-- The daily tables in DuckDB (generated: python -m purchase_agent.njt.shaping --sql duckdb).
-- Run from the folder that holds shaped/ (a copy of the bucket's shaped/, or the capture folder).

CREATE OR REPLACE MACRO approx_percentile(x, p) AS approx_quantile(x, p);  -- Athena's name

CREATE OR REPLACE VIEW messages AS SELECT * FROM read_json('shaped/v1/messages/*/*.jsonl.gz',
  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},
  columns = {'message_id': 'VARCHAR', 'chat_id': 'VARCHAR', 'type': 'VARCHAR', 'direction': 'VARCHAR', 'sender_role': 'VARCHAR', 'msg_type': 'VARCHAR', 'format': 'VARCHAR', 'language': 'VARCHAR', 'length': 'BIGINT', 'words': 'BIGINT', 'sent_at': 'VARCHAR', 'hour': 'BIGINT', 'weekday': 'VARCHAR', 'forwarded': 'BOOLEAN', 'reply_to': 'VARCHAR', 'delivered_at': 'VARCHAR', 'read_at': 'VARCHAR', 'failed': 'BOOLEAN', 'agent_reply_seconds': 'DOUBLE', 'trader_id': 'VARCHAR'});

CREATE OR REPLACE VIEW offers AS SELECT * FROM read_json('shaped/v1/offers/*/*.jsonl.gz',
  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},
  columns = {'offer_id': 'VARCHAR', 'thread_id': 'VARCHAR', 'chat_id': 'VARCHAR', 'at': 'VARCHAR', 'record_id': 'VARCHAR', 'message_id': 'VARCHAR', 'status': 'VARCHAR', 'outcome': 'VARCHAR', 'tab': 'VARCHAR', 'key': 'VARCHAR', 'brand': 'VARCHAR', 'family': 'VARCHAR', 'family_written': 'BOOLEAN', 'model': 'VARCHAR', 'cpu_tier': 'VARCHAR', 'cpu_gen': 'BIGINT', 'ram_gb': 'DOUBLE', 'storage_gb': 'DOUBLE', 'condition': 'VARCHAR', 'sources': 'MAP(VARCHAR, VARCHAR)', 'their_price_inr': 'DOUBLE', 'comparable_price_inr': 'DOUBLE', 'qty': 'BIGINT', 'gst_terms': 'VARCHAR', 'location': 'VARCHAR', 'target_inr': 'DOUBLE', 'ratio': 'DOUBLE', 'counters': 'BIGINT', 'last_counter_inr': 'DOUBLE', 'price_first': 'BOOLEAN', 'requirement_ids': 'VARCHAR', 'lot': 'BOOLEAN', 'attachment_kind': 'VARCHAR', 'received_at': 'VARCHAR', 'flags': 'VARCHAR', 'trader_id': 'VARCHAR'});

CREATE OR REPLACE VIEW price_observations AS SELECT * FROM read_json('shaped/v1/price_observations/*/*.jsonl.gz',
  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},
  columns = {'key': 'VARCHAR', 'comparable_price_inr': 'DOUBLE', 'their_price_inr': 'DOUBLE', 'gst_terms': 'VARCHAR', 'condition': 'VARCHAR', 'qty': 'BIGINT', 'trader': 'VARCHAR', 'at': 'VARCHAR', 'source_kind': 'VARCHAR', 'our_counter_inr': 'DOUBLE', 'target_inr': 'DOUBLE', 'record_id': 'VARCHAR', 'thread_id': 'VARCHAR', 'trader_id': 'VARCHAR'});

CREATE OR REPLACE VIEW negotiations AS SELECT * FROM read_json('shaped/v1/negotiations/*/*.jsonl.gz',
  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},
  columns = {'thread_id': 'VARCHAR', 'chat_id': 'VARCHAR', 'key': 'VARCHAR', 'first_price_inr': 'DOUBLE', 'final_price_inr': 'DOUBLE', 'trader_prices': 'BIGINT', 'our_counters_inr': 'DOUBLE[]', 'counters': 'BIGINT', 'asks': 'BIGINT', 'best_price_requests': 'BIGINT', 'price_first': 'BOOLEAN', 'target_inr': 'DOUBLE', 'started_at': 'VARCHAR', 'ended_at': 'VARCHAR', 'hours': 'DOUBLE', 'status': 'VARCHAR', 'outcome': 'VARCHAR', 'lost_reason': 'VARCHAR', 'versions': 'BIGINT', 'agreed_price_inr': 'DOUBLE', 'buyer_status': 'VARCHAR', 'buyer_status_at': 'VARCHAR', 'trader_id': 'VARCHAR'});

CREATE OR REPLACE VIEW requirements AS SELECT * FROM read_json('shaped/v1/requirements/*/*.jsonl.gz',
  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},
  columns = {'req_id': 'VARCHAR', 'type': 'VARCHAR', 'device': 'VARCHAR', 'item_group': 'VARCHAR', 'brands': 'VARCHAR[]', 'models': 'VARCHAR[]', 'processors': 'VARCHAR[]', 'qty': 'DOUBLE', 'price_band': 'VARCHAR', 'priority': 'BOOLEAN', 'created_at': 'VARCHAR', 'version': 'VARCHAR'});

CREATE OR REPLACE VIEW requirement_fill AS SELECT * FROM read_json('shaped/v1/requirement_fill/*/*.jsonl.gz',
  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},
  columns = {'req_id': 'VARCHAR', 'offers': 'BIGINT', 'units': 'BIGINT', 'best_ratio': 'DOUBLE', 'best_price_inr': 'DOUBLE', 'first_offer_at': 'VARCHAR', 'winning_units': 'BIGINT'});

CREATE OR REPLACE VIEW pushes AS SELECT * FROM read_json('shaped/v1/pushes/*/*.jsonl.gz',
  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},
  columns = {'push_id': 'VARCHAR', 'chat_id': 'VARCHAR', 'template': 'VARCHAR', 'category': 'VARCHAR', 'lines': 'BIGINT', 'status': 'VARCHAR', 'sent_at': 'VARCHAR', 'delivered_at': 'VARCHAR', 'read_at': 'VARCHAR', 'replied_at': 'VARCHAR', 'offers_within_24h': 'BIGINT', 'cost_inr': 'DOUBLE', 'trader_id': 'VARCHAR'});

CREATE OR REPLACE VIEW traders_daily AS SELECT * FROM read_json('shaped/v1/traders_daily/*/*.jsonl.gz',
  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},
  columns = {'chat_id': 'VARCHAR', 'messages_in': 'BIGINT', 'messages_out': 'BIGINT', 'buyer_messages': 'BIGINT', 'median_reply_seconds': 'DOUBLE', 'offers': 'BIGINT', 'units': 'BIGINT', 'outcomes': 'MAP(VARCHAR, BIGINT)', 'person_touches': 'BIGINT', 'trader_id': 'VARCHAR'});

CREATE OR REPLACE VIEW conversations AS SELECT * FROM read_json('shaped/v1/conversations/*/*.jsonl.gz',
  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},
  columns = {'chat_id': 'VARCHAR', 'agent_only': 'BOOLEAN', 'question_rounds': 'BIGINT', 're_asks': 'BIGINT', 'escalations': 'BIGINT', 'takeovers': 'BIGINT', 'drafts_for_a_buyer': 'BIGINT', 'trader_id': 'VARCHAR'});

CREATE OR REPLACE VIEW human_actions AS SELECT * FROM read_json('shaped/v1/human_actions/*/*.jsonl.gz',
  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},
  columns = {'at': 'VARCHAR', 'kind': 'VARCHAR', 'tab': 'VARCHAR', 'row_key': 'VARCHAR', 'column_name': 'VARCHAR', 'chat_id': 'VARCHAR', 'who': 'VARCHAR', 'seconds_after_draft': 'DOUBLE', 'trader_id': 'VARCHAR'});

CREATE OR REPLACE VIEW llm_usage AS SELECT * FROM read_json('shaped/v1/llm_usage/*/*.jsonl.gz',
  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},
  columns = {'at': 'VARCHAR', 'chat_id': 'VARCHAR', 'message_id': 'VARCHAR', 'purpose': 'VARCHAR', 'model': 'VARCHAR', 'prompt_version': 'VARCHAR', 'status': 'VARCHAR', 'input_tokens': 'BIGINT', 'cached_input_tokens': 'BIGINT', 'cache_write_tokens': 'BIGINT', 'output_tokens': 'BIGINT', 'reasoning_tokens': 'BIGINT', 'cost_usd': 'DOUBLE', 'seconds': 'DOUBLE', 'cache_hit': 'BOOLEAN', 'backfilled': 'BOOLEAN', 'trader_id': 'VARCHAR'});

CREATE OR REPLACE VIEW agent_timings AS SELECT * FROM read_json('shaped/v1/agent_timings/*/*.jsonl.gz',
  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},
  columns = {'message_id': 'VARCHAR', 'chat_id': 'VARCHAR', 'at': 'VARCHAR', 'handled_seconds': 'DOUBLE', 'llm_seconds': 'DOUBLE', 'first_reply_seconds': 'DOUBLE', 'quiet_waited_seconds': 'DOUBLE', 'trader_id': 'VARCHAR'});

CREATE OR REPLACE VIEW reply_timings AS SELECT * FROM read_json('shaped/v1/reply_timings/*/*.jsonl.gz',
  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},
  columns = {'reply_id': 'VARCHAR', 'chat_id': 'VARCHAR', 'at': 'VARCHAR', 'action': 'VARCHAR', 'mode': 'VARCHAR', 'trader_at': 'VARCHAR', 'made_at': 'VARCHAR', 'waited_for': 'VARCHAR', 'held': 'VARCHAR[]', 'reply_seconds': 'DOUBLE', 'made_seconds': 'DOUBLE', 'sent_after_made_seconds': 'DOUBLE', 'attempts': 'BIGINT', 'trader_id': 'VARCHAR'});

CREATE OR REPLACE VIEW daily_metrics AS SELECT * FROM read_json('shaped/v1/daily_metrics/*/*.jsonl.gz',
  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},
  columns = {'messages_in': 'BIGINT', 'messages_out': 'BIGINT', 'traders_active': 'BIGINT', 'coverage': 'DOUBLE', 'offers_new': 'BIGINT', 'offer_versions': 'BIGINT', 'offers_priced': 'BIGINT', 'winning': 'BIGINT', 'lost': 'BIGINT', 'escalated': 'BIGINT', 'bought': 'BIGINT', 'price_observations': 'BIGINT', 'agent_only_share': 'DOUBLE', 'approvals': 'BIGINT', 'edits': 'BIGINT', 'takeovers': 'BIGINT', 'llm_calls': 'BIGINT', 'llm_cost_usd': 'DOUBLE', 'pushes_sent': 'BIGINT', 'median_first_reply_seconds': 'DOUBLE'});


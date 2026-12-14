-- PostgreSQL schema, compiled from app/db/models.py via scripts/postgres_ddl.py
-- Generated, not hand-written. Tables: audit_log, catalog_overrides, eval_runs, kb_chunks, leads, policy_overrides, reports, system_state, bookings, conversations, discount_requests, escalations, eval_results, followups, hallucination_flags, lead_summaries, llm_calls, outbox, tool_calls, messages, payments, lead_facts, objections

CREATE TABLE audit_log (
	id SERIAL NOT NULL, 
	actor VARCHAR(64) NOT NULL, 
	action VARCHAR(64) NOT NULL, 
	entity VARCHAR(48), 
	entity_id VARCHAR(48), 
	diff_json JSON, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_audit_log_action ON audit_log (action);
CREATE TABLE catalog_overrides (
	id SERIAL NOT NULL, 
	product_id VARCHAR(40) NOT NULL, 
	patch_json JSON NOT NULL, 
	updated_by VARCHAR(64) NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_catalog_override_product UNIQUE (product_id)
);
CREATE INDEX ix_catalog_overrides_product_id ON catalog_overrides (product_id);
CREATE TABLE eval_runs (
	id SERIAL NOT NULL, 
	run_name VARCHAR(80) NOT NULL, 
	git_sha VARCHAR(40), 
	started_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	finished_at TIMESTAMP WITH TIME ZONE, 
	config_json JSON, 
	metrics_json JSON, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_eval_runs_run_name ON eval_runs (run_name);
CREATE TABLE kb_chunks (
	id SERIAL NOT NULL, 
	doc VARCHAR(120) NOT NULL, 
	section VARCHAR(160) NOT NULL, 
	text TEXT NOT NULL, 
	embedding JSON, 
	metadata_json JSON, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_kb_chunks_doc ON kb_chunks (doc);
CREATE INDEX ix_kb_chunks_doc_section ON kb_chunks (doc, section);
CREATE TABLE leads (
	id SERIAL NOT NULL, 
	external_id VARCHAR(128), 
	name VARCHAR(120), 
	phone_e164 VARCHAR(20), 
	email VARCHAR(160), 
	city VARCHAR(80), 
	source VARCHAR(60), 
	campaign VARCHAR(80), 
	status VARCHAR(24) NOT NULL, 
	stage VARCHAR(24) NOT NULL, 
	score FLOAT, 
	score_explanation JSON, 
	disposition VARCHAR(64), 
	loss_reason VARCHAR(64), 
	preferred_channel VARCHAR(20), 
	preferred_time_window VARCHAR(32), 
	language VARCHAR(12) NOT NULL, 
	consent_whatsapp BOOLEAN NOT NULL, 
	consent_email BOOLEAN NOT NULL, 
	consent_call BOOLEAN NOT NULL, 
	consent_source VARCHAR(80), 
	consent_timestamp TIMESTAMP WITH TIME ZONE, 
	do_not_contact BOOLEAN NOT NULL, 
	opted_out_at TIMESTAMP WITH TIME ZONE, 
	assigned_human VARCHAR(80), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_leads_city ON leads (city);
CREATE INDEX ix_leads_disposition ON leads (disposition);
CREATE INDEX ix_leads_do_not_contact ON leads (do_not_contact);
CREATE INDEX ix_leads_email ON leads (email);
CREATE UNIQUE INDEX ix_leads_external_id ON leads (external_id);
CREATE INDEX ix_leads_phone_e164 ON leads (phone_e164);
CREATE INDEX ix_leads_source ON leads (source);
CREATE INDEX ix_leads_stage ON leads (stage);
CREATE INDEX ix_leads_status ON leads (status);
CREATE TABLE policy_overrides (
	id SERIAL NOT NULL, 
	path VARCHAR(120) NOT NULL, 
	value_json JSON NOT NULL, 
	updated_by VARCHAR(64) NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (path)
);
CREATE TABLE reports (
	id SERIAL NOT NULL, 
	report_date VARCHAR(10) NOT NULL, 
	markdown TEXT NOT NULL, 
	html TEXT NOT NULL, 
	aggregates_json JSON, 
	delivered_to VARCHAR(200), 
	delivered_at TIMESTAMP WITH TIME ZONE, 
	status VARCHAR(20) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_reports_report_date ON reports (report_date);
CREATE TABLE system_state (
	key VARCHAR(64) NOT NULL, 
	value_json JSON, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (key)
);
CREATE TABLE bookings (
	id SERIAL NOT NULL, 
	lead_id INTEGER NOT NULL, 
	product_id VARCHAR(40) NOT NULL, 
	slot_start TIMESTAMP WITH TIME ZONE NOT NULL, 
	location VARCHAR(120) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(lead_id) REFERENCES leads (id)
);
CREATE INDEX ix_bookings_lead_id ON bookings (lead_id);
CREATE INDEX ix_bookings_status ON bookings (status);
CREATE TABLE conversations (
	id SERIAL NOT NULL, 
	lead_id INTEGER NOT NULL, 
	channel VARCHAR(20) NOT NULL, 
	started_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	ended_at TIMESTAMP WITH TIME ZONE, 
	status VARCHAR(20) NOT NULL, 
	summary TEXT, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(lead_id) REFERENCES leads (id)
);
CREATE INDEX ix_conversations_lead_id ON conversations (lead_id);
CREATE TABLE discount_requests (
	id SERIAL NOT NULL, 
	lead_id INTEGER NOT NULL, 
	product_id VARCHAR(40), 
	requested_pct FLOAT NOT NULL, 
	decision VARCHAR(24) NOT NULL, 
	reason TEXT NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(lead_id) REFERENCES leads (id)
);
CREATE INDEX ix_discount_requests_lead_id ON discount_requests (lead_id);
CREATE TABLE escalations (
	id SERIAL NOT NULL, 
	lead_id INTEGER NOT NULL, 
	reason VARCHAR(48) NOT NULL, 
	severity VARCHAR(12) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	summary TEXT, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	resolved_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(lead_id) REFERENCES leads (id)
);
CREATE INDEX ix_escalations_lead_id ON escalations (lead_id);
CREATE INDEX ix_escalations_status ON escalations (status);
CREATE TABLE eval_results (
	id SERIAL NOT NULL, 
	run_id INTEGER NOT NULL, 
	case_id VARCHAR(80) NOT NULL, 
	metric VARCHAR(48) NOT NULL, 
	score FLOAT NOT NULL, 
	passed BOOLEAN NOT NULL, 
	detail_json JSON, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(run_id) REFERENCES eval_runs (id)
);
CREATE INDEX ix_eval_results_run_id ON eval_results (run_id);
CREATE TABLE followups (
	id SERIAL NOT NULL, 
	lead_id INTEGER NOT NULL, 
	due_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	channel VARCHAR(20) NOT NULL, 
	reason VARCHAR(160), 
	context_json JSON, 
	status VARCHAR(16) NOT NULL, 
	attempt_no INTEGER NOT NULL, 
	created_by VARCHAR(16) NOT NULL, 
	policy_decision_json JSON, 
	idempotency_key VARCHAR(120), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(lead_id) REFERENCES leads (id), 
	UNIQUE (idempotency_key)
);
CREATE INDEX ix_followups_due_at ON followups (due_at);
CREATE INDEX ix_followups_lead_id ON followups (lead_id);
CREATE INDEX ix_followups_status ON followups (status);
CREATE TABLE hallucination_flags (
	id SERIAL NOT NULL, 
	trace_id VARCHAR(24) NOT NULL, 
	lead_id INTEGER, 
	claim TEXT NOT NULL, 
	reason TEXT NOT NULL, 
	action VARCHAR(16) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(lead_id) REFERENCES leads (id)
);
CREATE INDEX ix_hallucination_flags_trace_id ON hallucination_flags (trace_id);
CREATE TABLE lead_summaries (
	lead_id INTEGER NOT NULL, 
	rolling_summary TEXT NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (lead_id), 
	FOREIGN KEY(lead_id) REFERENCES leads (id)
);
CREATE TABLE llm_calls (
	id SERIAL NOT NULL, 
	trace_id VARCHAR(24) NOT NULL, 
	lead_id INTEGER, 
	purpose VARCHAR(16) NOT NULL, 
	provider VARCHAR(24) NOT NULL, 
	model VARCHAR(64) NOT NULL, 
	in_tokens INTEGER NOT NULL, 
	out_tokens INTEGER NOT NULL, 
	latency_ms INTEGER NOT NULL, 
	cost_usd FLOAT NOT NULL, 
	cost_inr FLOAT NOT NULL, 
	success BOOLEAN NOT NULL, 
	error TEXT, 
	fallback_used BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(lead_id) REFERENCES leads (id)
);
CREATE INDEX ix_llm_calls_lead_id ON llm_calls (lead_id);
CREATE INDEX ix_llm_calls_trace_id ON llm_calls (trace_id);
CREATE TABLE outbox (
	id SERIAL NOT NULL, 
	lead_id INTEGER NOT NULL, 
	channel VARCHAR(20) NOT NULL, 
	to_address VARCHAR(160) NOT NULL, 
	body TEXT NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	provider_message_id VARCHAR(120), 
	error TEXT, 
	idempotency_key VARCHAR(120), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(lead_id) REFERENCES leads (id), 
	UNIQUE (idempotency_key)
);
CREATE INDEX ix_outbox_lead_id ON outbox (lead_id);
CREATE INDEX ix_outbox_status ON outbox (status);
CREATE TABLE tool_calls (
	id SERIAL NOT NULL, 
	trace_id VARCHAR(24) NOT NULL, 
	lead_id INTEGER, 
	name VARCHAR(48) NOT NULL, 
	args_json JSON, 
	result_json JSON, 
	success BOOLEAN NOT NULL, 
	latency_ms INTEGER NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(lead_id) REFERENCES leads (id)
);
CREATE INDEX ix_tool_calls_lead_id ON tool_calls (lead_id);
CREATE INDEX ix_tool_calls_trace_id ON tool_calls (trace_id);
CREATE TABLE messages (
	id SERIAL NOT NULL, 
	conversation_id INTEGER NOT NULL, 
	lead_id INTEGER NOT NULL, 
	channel VARCHAR(20) NOT NULL, 
	direction VARCHAR(10) NOT NULL, 
	text TEXT NOT NULL, 
	intent VARCHAR(48), 
	sentiment VARCHAR(16), 
	trace_id VARCHAR(24), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(conversation_id) REFERENCES conversations (id), 
	FOREIGN KEY(lead_id) REFERENCES leads (id)
);
CREATE INDEX ix_messages_conversation_id ON messages (conversation_id);
CREATE INDEX ix_messages_lead_id ON messages (lead_id);
CREATE INDEX ix_messages_trace_id ON messages (trace_id);
CREATE TABLE payments (
	id SERIAL NOT NULL, 
	lead_id INTEGER NOT NULL, 
	booking_id INTEGER, 
	amount FLOAT NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	link VARCHAR(300), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(lead_id) REFERENCES leads (id), 
	FOREIGN KEY(booking_id) REFERENCES bookings (id)
);
CREATE INDEX ix_payments_lead_id ON payments (lead_id);
CREATE TABLE lead_facts (
	id SERIAL NOT NULL, 
	lead_id INTEGER NOT NULL, 
	key VARCHAR(64) NOT NULL, 
	value TEXT NOT NULL, 
	confidence FLOAT NOT NULL, 
	source_message_id INTEGER, 
	status VARCHAR(16) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(lead_id) REFERENCES leads (id), 
	FOREIGN KEY(source_message_id) REFERENCES messages (id)
);
CREATE INDEX ix_lead_facts_key ON lead_facts (key);
CREATE INDEX ix_lead_facts_lead_id ON lead_facts (lead_id);
CREATE TABLE objections (
	id SERIAL NOT NULL, 
	lead_id INTEGER NOT NULL, 
	category VARCHAR(32) NOT NULL, 
	text TEXT NOT NULL, 
	handled BOOLEAN NOT NULL, 
	message_id INTEGER, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(lead_id) REFERENCES leads (id), 
	FOREIGN KEY(message_id) REFERENCES messages (id)
);
CREATE INDEX ix_objections_category ON objections (category);
CREATE INDEX ix_objections_lead_id ON objections (lead_id);

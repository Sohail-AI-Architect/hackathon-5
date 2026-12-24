-- =====================================================
-- Customer Success Digital FTE - PostgreSQL CRM Schema
-- =====================================================

-- Enable pgvector extension for knowledge base embeddings
CREATE EXTENSION IF NOT EXISTS vector;

-- =====================================================
-- customers: Core customer information
-- =====================================================
CREATE TABLE customers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_customers_created_at ON customers (created_at DESC);

-- =====================================================
-- customer_identifiers: Link customers to channel-specific IDs
-- =====================================================
CREATE TABLE customer_identifiers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id UUID NOT NULL REFERENCES customers (id) ON DELETE CASCADE,
    identifier_type TEXT NOT NULL CHECK (
        identifier_type IN ('email', 'phone', 'whatsapp_id', 'web_user_id', 'gmail_id')
    ),
    identifier_value TEXT NOT NULL,
    channel TEXT NOT NULL CHECK (channel IN ('web', 'gmail', 'whatsapp')),
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (customer_id, identifier_type, channel)
);

-- Partial unique index: only one primary identifier per value+channel.
CREATE UNIQUE INDEX idx_primary_identifier_unique
    ON customer_identifiers (identifier_value, channel)
    WHERE is_primary = TRUE;

CREATE INDEX idx_customer_identifiers_customer_id ON customer_identifiers (customer_id);
CREATE INDEX idx_customer_identifiers_lookup
    ON customer_identifiers (identifier_type, identifier_value, channel);
CREATE INDEX idx_customer_identifiers_channel
    ON customer_identifiers (channel, is_primary DESC);

-- =====================================================
-- channel_configs: Channel integration configurations
-- (created before conversations because conversations references it)
-- =====================================================
CREATE TABLE channel_configs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    channel_name TEXT NOT NULL UNIQUE CHECK (channel_name IN ('web', 'gmail', 'whatsapp')),
    config JSONB NOT NULL DEFAULT '{}'::jsonb,
    webhook_secret TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    rate_limit_per_minute INTEGER NOT NULL DEFAULT 60,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_channel_configs_active ON channel_configs (is_active) WHERE is_active = TRUE;

-- =====================================================
-- conversations: Thread of messages grouped by context
-- =====================================================
CREATE TABLE conversations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id UUID NOT NULL REFERENCES customers (id) ON DELETE CASCADE,
    channel_id UUID NOT NULL REFERENCES channel_configs (id),
    subject TEXT,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'closed', 'escalated', 'pending')),
    closed_at TIMESTAMPTZ,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_conversations_customer_id ON conversations (customer_id);
CREATE INDEX idx_conversations_channel_id ON conversations (channel_id);
CREATE INDEX idx_conversations_status ON conversations (status);
CREATE INDEX idx_conversations_updated_at ON conversations (updated_at DESC);
CREATE INDEX idx_conversations_created_at ON conversations (created_at DESC);

-- =====================================================
-- messages: Individual message within a conversation
-- =====================================================
CREATE TABLE messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    sender_type TEXT NOT NULL CHECK (sender_type IN ('customer', 'agent', 'system')),
    sender_id UUID,
    channel_message_id TEXT,
    message_type TEXT NOT NULL DEFAULT 'text'
        CHECK (message_type IN ('text', 'image', 'file', 'audio', 'video')),
    content TEXT NOT NULL,
    raw_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_messages_conversation_id ON messages (conversation_id);
CREATE INDEX idx_messages_created_at ON messages (created_at DESC);
CREATE INDEX idx_messages_sender_type ON messages (sender_type);
CREATE INDEX idx_messages_channel_message_id
    ON messages (channel_message_id)
    WHERE channel_message_id IS NOT NULL;

-- =====================================================
-- tickets: LLM-generated support tickets (may span conversations)
-- =====================================================
CREATE TABLE tickets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    customer_id UUID NOT NULL REFERENCES customers (id) ON DELETE CASCADE,
    priority TEXT NOT NULL DEFAULT 'medium'
        CHECK (priority IN ('low', 'medium', 'high', 'critical')),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'in_progress', 'resolved', 'closed', 'escalated')),
    assigned_agent_id UUID,
    escalation_reason TEXT,
    resolved_at TIMESTAMPTZ,
    sla_deadline TIMESTAMPTZ,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_tickets_customer_id ON tickets (customer_id);
CREATE INDEX idx_tickets_conversation_id ON tickets (conversation_id);
CREATE INDEX idx_tickets_status ON tickets (status);
CREATE INDEX idx_tickets_priority ON tickets (priority DESC);
CREATE INDEX idx_tickets_assigned_agent
    ON tickets (assigned_agent_id)
    WHERE assigned_agent_id IS NOT NULL;
CREATE INDEX idx_tickets_sla_deadline
    ON tickets (sla_deadline)
    WHERE sla_deadline IS NOT NULL;
CREATE INDEX idx_tickets_created_at ON tickets (created_at DESC);

-- =====================================================
-- knowledge_base: Articles and documentation with embeddings
-- =====================================================
CREATE TABLE knowledge_base (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    embedding VECTOR(1536),
    category TEXT NOT NULL,
    tags TEXT[] NOT NULL DEFAULT '{}'::text[],
    source_url TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_knowledge_base_category ON knowledge_base (category) WHERE is_active = TRUE;
CREATE INDEX idx_knowledge_base_tags ON knowledge_base USING GIN (tags);
CREATE INDEX idx_knowledge_base_active ON knowledge_base (is_active) WHERE is_active = TRUE;
CREATE INDEX idx_knowledge_base_embedding
    ON knowledge_base USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);

-- =====================================================
-- agent_metrics: Performance metrics for AI agents
-- =====================================================
CREATE TABLE agent_metrics (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    message_id UUID REFERENCES messages (id) ON DELETE SET NULL,
    conversation_id UUID NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    agent_type TEXT NOT NULL CHECK (agent_type IN ('openai', 'rule_based', 'human')),
    tokens_used INTEGER NOT NULL CHECK (tokens_used >= 0),
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    latency_ms INTEGER NOT NULL CHECK (latency_ms >= 0),
    confidence_score DOUBLE PRECISION CHECK (
        confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1)
    ),
    model_used TEXT,
    tool_calls INTEGER NOT NULL DEFAULT 0,
    tool_response_time_ms INTEGER,
    error_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_agent_metrics_conversation_id ON agent_metrics (conversation_id);
CREATE INDEX idx_agent_metrics_created_at ON agent_metrics (created_at DESC);
CREATE INDEX idx_agent_metrics_agent_type ON agent_metrics (agent_type);
CREATE INDEX idx_agent_metrics_message_id
    ON agent_metrics (message_id)
    WHERE message_id IS NOT NULL;

-- =====================================================
-- Triggers for automatic timestamp updates
-- =====================================================
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS update_customers_updated_at ON customers;
CREATE TRIGGER update_customers_updated_at
    BEFORE UPDATE ON customers
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_conversations_updated_at ON conversations;
CREATE TRIGGER update_conversations_updated_at
    BEFORE UPDATE ON conversations
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_messages_updated_at ON messages;
CREATE TRIGGER update_messages_updated_at
    BEFORE UPDATE ON messages
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_tickets_updated_at ON tickets;
CREATE TRIGGER update_tickets_updated_at
    BEFORE UPDATE ON tickets
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_knowledge_base_updated_at ON knowledge_base;
CREATE TRIGGER update_knowledge_base_updated_at
    BEFORE UPDATE ON knowledge_base
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_channel_configs_updated_at ON channel_configs;
CREATE TRIGGER update_channel_configs_updated_at
    BEFORE UPDATE ON channel_configs
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_agent_metrics_updated_at ON agent_metrics;
CREATE TRIGGER update_agent_metrics_updated_at
    BEFORE UPDATE ON agent_metrics
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- =====================================================
-- Seed required channel configuration rows (idempotent)
-- =====================================================
INSERT INTO channel_configs (channel_name, config)
VALUES
    ('web', '{}'::jsonb),
    ('gmail', '{}'::jsonb),
    ('whatsapp', '{}'::jsonb)
ON CONFLICT (channel_name) DO NOTHING;

-- =====================================================
-- Views for common queries
-- =====================================================
CREATE OR REPLACE VIEW active_conversations AS
SELECT
    c.id,
    c.customer_id,
    c.channel_id,
    c.subject,
    c.status,
    c.created_at,
    c.updated_at,
    (
        SELECT m.content
        FROM messages m
        WHERE m.conversation_id = c.id
        ORDER BY m.created_at DESC
        LIMIT 1
    ) AS latest_message,
    (
        SELECT m.created_at
        FROM messages m
        WHERE m.conversation_id = c.id
        ORDER BY m.created_at DESC
        LIMIT 1
    ) AS latest_message_at
FROM conversations c
WHERE c.status = 'active';

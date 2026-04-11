-- =====================================================
-- Customer Success Digital FTE - PostgreSQL CRM Schema
-- =====================================================

-- Enable UUID extension
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Enable pgvector extension for knowledge base embeddings
CREATE EXTENSION IF NOT EXISTS vector;

-- =====================================================
-- customers: Core customer information
-- =====================================================
CREATE TABLE customers (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    metadata JSONB DEFAULT '{}' -- Additional customer data (demographics, preferences, etc.)
);

CREATE INDEX idx_customers_created_at ON customers(created_at DESC);

-- =====================================================
-- customer_identifiers: Link customers to channel-specific IDs
-- =====================================================
CREATE TABLE customer_identifiers (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    customer_id UUID NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    identifier_type TEXT NOT NULL CHECK (identifier_type IN ('email', 'phone', 'whatsapp_id', 'web_user_id', 'gmail_id')),
    identifier_value TEXT NOT NULL,
    channel TEXT NOT NULL CHECK (channel IN ('web', 'gmail', 'whatsapp')),
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(customer_id, identifier_type, channel),
    UNIQUE(identifier_value, channel) WHERE is_primary = TRUE
);

CREATE INDEX idx_customer_identifiers_customer_id ON customer_identifiers(customer_id);
CREATE INDEX idx_customer_identifiers_lookup ON customer_identifiers(identifier_type, identifier_value, channel);
CREATE INDEX idx_customer_identifiers_channel ON customer_identifiers(channel, is_primary DESC);

-- =====================================================
-- conversations: Thread of messages (grouped by context)
-- =====================================================
CREATE TABLE conversations (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    customer_id UUID NOT NULL REFERENCES customers(id),
    channel_id UUID NOT NULL REFERENCES channel_configs(id),
    subject TEXT,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'closed', 'escalated', 'pending')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    closed_at TIMESTAMPTZ,
    metadata JSONB DEFAULT '{}' -- Conversation context, tags, custom fields
);

CREATE INDEX idx_conversations_customer_id ON conversations(customer_id);
CREATE INDEX idx_conversations_channel_id ON conversations(channel_id);
CREATE INDEX idx_conversations_status ON conversations(status);
CREATE INDEX idx_conversations_updated_at ON conversations(updated_at DESC);
CREATE INDEX idx_conversations_created_at ON conversations(created_at DESC);

-- =====================================================
-- messages: Individual message within a conversation
-- =====================================================
CREATE TABLE messages (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    sender_type TEXT NOT NULL CHECK (sender_type IN ('customer', 'agent', 'system')),
    sender_id UUID, -- NULL for system, customer_id for customer, agent_id for agent
    channel_message_id TEXT, -- Original ID from channel (for deduplication)
    message_type TEXT NOT NULL DEFAULT 'text' CHECK (message_type IN ('text', 'image', 'file', 'audio', 'video')),
    content TEXT NOT NULL,
    raw_payload JSONB DEFAULT '{}', -- Full original payload from channel
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    metadata JSONB DEFAULT '{}' -- Processing metadata, sentiment, intent, etc.
);

CREATE INDEX idx_messages_conversation_id ON messages(conversation_id);
CREATE INDEX idx_messages_created_at ON messages(created_at DESC);
CREATE INDEX idx_messages_sender_type ON messages(sender_type);
CREATE INDEX idx_messages_channel_message_id ON messages(channel_message_id) WHERE channel_message_id IS NOT NULL;

-- =====================================================
-- tickets: LLM-generated support tickets (may span conversations)
-- =====================================================
CREATE TABLE tickets (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    conversation_id UUID NOT NULL REFERENCES conversations(id),
    customer_id UUID NOT NULL REFERENCES customers(id),
    priority TEXT NOT NULL DEFAULT 'medium' CHECK (priority IN ('low', 'medium', 'high', 'critical')),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_progress', 'resolved', 'closed', 'escalated')),
    assigned_agent_id UUID, -- NULL for unassigned, system ID for AI agents
    escalation_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ,
    sla_deadline TIMESTAMPTZ,
    metadata JSONB DEFAULT '{}' -- Ticket context, categories, custom fields
);

CREATE INDEX idx_tickets_customer_id ON tickets(customer_id);
CREATE INDEX idx_tickets_conversation_id ON tickets(conversation_id);
CREATE INDEX idx_tickets_status ON tickets(status);
CREATE INDEX idx_tickets_priority ON tickets(priority DESC);
CREATE INDEX idx_tickets_assigned_agent ON tickets(assigned_agent_id) WHERE assigned_agent_id IS NOT NULL;
CREATE INDEX idx_tickets_sla_deadline ON tickets(sla_deadline) WHERE sla_deadline IS NOT NULL;
CREATE INDEX idx_tickets_created_at ON tickets(created_at DESC);

-- =====================================================
-- knowledge_base: Articles and documentation with embeddings
-- =====================================================
CREATE TABLE knowledge_base (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    embedding VECTOR(1536), -- OpenAI embedding dimension (adjust if using different model)
    category TEXT NOT NULL,
    tags TEXT[] DEFAULT '{}',
    source_url TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_knowledge_base_category ON knowledge_base(category) WHERE is_active = TRUE;
CREATE INDEX idx_knowledge_base_tags ON knowledge_base USING GIN(tags);
CREATE INDEX idx_knowledge_base_active ON knowledge_base(is_active) WHERE is_active = TRUE;
CREATE INDEX idx_knowledge_base_embedding ON knowledge_base USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100) WHERE is_active = TRUE AND embedding IS NOT NULL;

-- =====================================================
-- channel_configs: Channel integration configurations
-- =====================================================
CREATE TABLE channel_configs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    channel_name TEXT NOT NULL UNIQUE CHECK (channel_name IN ('web', 'gmail', 'whatsapp')),
    config JSONB NOT NULL DEFAULT '{}', -- Encrypted credentials, webhook URLs, API keys
    webhook_secret TEXT, -- For verifying webhook signatures
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    rate_limit_per_minute INTEGER DEFAULT 60,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_channel_configs_active ON channel_configs(is_active) WHERE is_active = TRUE;

-- =====================================================
-- agent_metrics: Performance metrics for AI agents
-- =====================================================
CREATE TABLE agent_metrics (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    message_id UUID REFERENCES messages(id),
    conversation_id UUID NOT NULL REFERENCES conversations(id),
    agent_type TEXT NOT NULL CHECK (agent_type IN ('openai', 'rule_based', 'human')),
    tokens_used INTEGER NOT NULL CHECK (tokens_used >= 0),
    prompt_tokens INTEGER, -- Input tokens sent to LLM
    completion_tokens INTEGER, -- Output tokens generated by LLM
    latency_ms INTEGER NOT NULL CHECK (latency_ms >= 0),
    confidence_score DECIMAL(3,2) CHECK (confidence_score >= 0 AND confidence_score <= 1),
    model_used TEXT, -- e.g., 'gpt-4-turbo-preview', 'gpt-3.5-turbo'
    tool_calls INTEGER DEFAULT 0,
    tool_response_time_ms INTEGER,
    error_count INTEGER DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_agent_metrics_conversation_id ON agent_metrics(conversation_id);
CREATE INDEX idx_agent_metrics_created_at ON agent_metrics(created_at DESC);
CREATE INDEX idx_agent_metrics_agent_type ON agent_metrics(agent_type);
CREATE INDEX idx_agent_metrics_message_id ON agent_metrics(message_id) WHERE message_id IS NOT NULL;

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

CREATE TRIGGER update_customers_updated_at
    BEFORE UPDATE ON customers
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_conversations_updated_at
    BEFORE UPDATE ON conversations
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_tickets_updated_at
    BEFORE UPDATE ON tickets
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_knowledge_base_updated_at
    BEFORE UPDATE ON knowledge_base
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_channel_configs_updated_at
    BEFORE UPDATE ON channel_configs
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- =====================================================
-- Views for common queries
-- =====================================================

-- Active conversations with latest message
CREATE VIEW active_conversations AS
SELECT
    c.*,
    kbm.embedding as customer_embedding
FROM conversations c
JOIN customers cust ON c.customer_id = cust.id
LEFT JOIN (
    SELECT customer_id, array_agg(embedding) as embedding
    FROM knowledge_base
    WHERE is_active = TRUE AND embedding IS NOT NULL
    GROUP BY customer_id
) kbm ON cust.id = kbm.customer_id
WHERE c.status = 'active';

-- V1.7 Migration: User Profiles, Persistent Conversations, Messages & Preferences
-- Target: Supabase PostgreSQL with strict Row Level Security (RLS)
-- Review before executing on Supabase SQL Editor. Never uses service_role for user operations.

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- 1. User Profiles (1:1 with auth.users)
CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email TEXT,
    display_name TEXT,
    avatar_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Conversations (strictly owned by user_id)
CREATE TABLE IF NOT EXISTS public.conversations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT 'Hội thoại mới',
    active_topic TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_conversations_user_updated
    ON public.conversations (user_id, updated_at DESC);

-- 3. Messages (ordered by seq_num, deduplicated by client_turn_id on Streamlit rerun)
CREATE TABLE IF NOT EXISTS public.messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES public.conversations(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'completed' CHECK (status IN ('completed', 'interrupted', 'cancelled', 'error')),
    seq_num INTEGER NOT NULL,
    client_turn_id TEXT NOT NULL,
    citations_meta JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_messages_conv_turn_role UNIQUE (conversation_id, client_turn_id, role)
);

CREATE INDEX IF NOT EXISTS idx_messages_conv_seq
    ON public.messages (conversation_id, seq_num ASC);

-- 4. User Learning Preferences
CREATE TABLE IF NOT EXISTS public.user_preferences (
    user_id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    preferred_language TEXT NOT NULL DEFAULT 'vi',
    explanation_level TEXT NOT NULL DEFAULT '',
    response_length TEXT NOT NULL DEFAULT '',
    include_translation BOOLEAN,
    hint_only_default BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- ROW LEVEL SECURITY (RLS) — Strict user-scoped isolation
-- ============================================================================

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_preferences ENABLE ROW LEVEL SECURITY;

-- profiles policies
CREATE POLICY "profiles_select_own" ON public.profiles
    FOR SELECT USING (auth.uid() = id);
CREATE POLICY "profiles_insert_own" ON public.profiles
    FOR INSERT WITH CHECK (auth.uid() = id);
CREATE POLICY "profiles_update_own" ON public.profiles
    FOR UPDATE USING (auth.uid() = id) WITH CHECK (auth.uid() = id);

-- conversations policies
CREATE POLICY "conversations_select_own" ON public.conversations
    FOR SELECT USING (auth.uid() = user_id);
CREATE POLICY "conversations_insert_own" ON public.conversations
    FOR INSERT WITH CHECK (auth.uid() = user_id);
CREATE POLICY "conversations_update_own" ON public.conversations
    FOR UPDATE USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
CREATE POLICY "conversations_delete_own" ON public.conversations
    FOR DELETE USING (auth.uid() = user_id);

-- messages policies (verify BOTH user_id AND parent conversation ownership!)
CREATE POLICY "messages_select_own" ON public.messages
    FOR SELECT USING (
        auth.uid() = user_id
        AND EXISTS (
            SELECT 1 FROM public.conversations c
            WHERE c.id = messages.conversation_id AND c.user_id = auth.uid()
        )
    );
CREATE POLICY "messages_insert_own" ON public.messages
    FOR INSERT WITH CHECK (
        auth.uid() = user_id
        AND EXISTS (
            SELECT 1 FROM public.conversations c
            WHERE c.id = messages.conversation_id AND c.user_id = auth.uid()
        )
    );
CREATE POLICY "messages_delete_own" ON public.messages
    FOR DELETE USING (
        auth.uid() = user_id
        AND EXISTS (
            SELECT 1 FROM public.conversations c
            WHERE c.id = messages.conversation_id AND c.user_id = auth.uid()
        )
    );

-- user_preferences policies
CREATE POLICY "prefs_select_own" ON public.user_preferences
    FOR SELECT USING (auth.uid() = user_id);
CREATE POLICY "prefs_upsert_own" ON public.user_preferences
    FOR INSERT WITH CHECK (auth.uid() = user_id);
CREATE POLICY "prefs_update_own" ON public.user_preferences
    FOR UPDATE USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

-- Future V1.8 extension hooks (uncomment when cloud document/exercise persistence is enabled):
-- CREATE TABLE public.documents (...);
-- CREATE TABLE public.document_versions (...);
-- CREATE TABLE public.exercise_sets (...);
-- CREATE TABLE public.exercise_attempts (...);

-- ============================================================
-- Explicit API permissions
-- ============================================================

REVOKE ALL ON TABLE
    public.profiles,
    public.conversations,
    public.messages,
    public.user_preferences
FROM PUBLIC, anon, authenticated;

GRANT USAGE ON SCHEMA public TO authenticated;

GRANT SELECT, INSERT, UPDATE
ON TABLE public.profiles
TO authenticated;

GRANT SELECT, INSERT, UPDATE, DELETE
ON TABLE public.conversations
TO authenticated;

GRANT SELECT, INSERT, DELETE
ON TABLE public.messages
TO authenticated;

GRANT SELECT, INSERT, UPDATE
ON TABLE public.user_preferences
TO authenticated;

-- ============================================================
-- Automatic updated_at
-- ============================================================

CREATE OR REPLACE FUNCTION public.v17_set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

REVOKE EXECUTE ON FUNCTION public.v17_set_updated_at()
FROM PUBLIC, anon, authenticated;

CREATE TRIGGER trg_profiles_updated_at
BEFORE UPDATE ON public.profiles
FOR EACH ROW
EXECUTE FUNCTION public.v17_set_updated_at();

CREATE TRIGGER trg_conversations_updated_at
BEFORE UPDATE ON public.conversations
FOR EACH ROW
EXECUTE FUNCTION public.v17_set_updated_at();

CREATE TRIGGER trg_preferences_updated_at
BEFORE UPDATE ON public.user_preferences
FOR EACH ROW
EXECUTE FUNCTION public.v17_set_updated_at();
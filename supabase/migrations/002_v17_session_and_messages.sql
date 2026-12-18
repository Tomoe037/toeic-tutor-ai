-- V1.7.1 Migration: Atomic Assistant Message Regenerate (SECURITY INVOKER + Column-Scoped UPDATE)
-- Review before executing on Supabase SQL Editor. Does not modify migration 001.

-- 1. Grant UPDATE ONLY on the 3 mutable assistant columns (never id, created_at, user_id, role, seq_num, client_turn_id)
GRANT UPDATE (content, status, citations_meta) ON TABLE public.messages TO authenticated;

-- 2. Strict UPDATE RLS policy: only own assistant messages inside own conversations
DROP POLICY IF EXISTS "messages_update_own_assistant" ON public.messages;
CREATE POLICY "messages_update_own_assistant" ON public.messages
    FOR UPDATE
    TO authenticated
    USING (
        auth.uid() = user_id
        AND role = 'assistant'
        AND EXISTS (
            SELECT 1 FROM public.conversations c
            WHERE c.id = messages.conversation_id
              AND c.user_id = auth.uid()
        )
    )
    WITH CHECK (
        auth.uid() = user_id
        AND role = 'assistant'
        AND EXISTS (
            SELECT 1 FROM public.conversations c
            WHERE c.id = messages.conversation_id
              AND c.user_id = auth.uid()
        )
    );

-- 3. Atomic UPDATE RPC (SECURITY INVOKER: runs with caller's RLS and column grants)
CREATE OR REPLACE FUNCTION public.replace_assistant_message_atomic(
    p_conversation_id UUID,
    p_client_turn_id TEXT,
    p_content TEXT,
    p_status TEXT DEFAULT 'completed',
    p_citations_meta JSONB DEFAULT '[]'::jsonb
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
DECLARE
    v_uid UUID := auth.uid();
    v_updated INTEGER := 0;
BEGIN
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Authentication required';
    END IF;

    UPDATE public.messages
    SET content = p_content,
        status = p_status,
        citations_meta = COALESCE(p_citations_meta, '[]'::jsonb)
    WHERE conversation_id = p_conversation_id
      AND user_id = v_uid
      AND client_turn_id = p_client_turn_id
      AND role = 'assistant'
      AND EXISTS (
          SELECT 1 FROM public.conversations c
          WHERE c.id = p_conversation_id
            AND c.user_id = v_uid
      );

    GET DIAGNOSTICS v_updated = ROW_COUNT;
    IF v_updated <> 1 THEN
        RAISE EXCEPTION 'Assistant message not found or not owned by current user';
    END IF;

    UPDATE public.conversations
    SET updated_at = NOW()
    WHERE id = p_conversation_id
      AND user_id = v_uid;

    RETURN TRUE;
END;
$$;

REVOKE ALL ON FUNCTION public.replace_assistant_message_atomic(UUID, TEXT, TEXT, TEXT, JSONB) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.replace_assistant_message_atomic(UUID, TEXT, TEXT, TEXT, JSONB) TO authenticated;

REVOKE EXECUTE ON FUNCTION public.replace_assistant_message_atomic(UUID, TEXT, TEXT, TEXT, JSONB) FROM anon;

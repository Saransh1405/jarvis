-- Chats are now named after their first message. Name the ones from before that.
UPDATE conversations c
SET title = CASE WHEN length(m.text) > 60 THEN rtrim(left(m.text, 60)) || '…' ELSE m.text END
FROM (
    SELECT DISTINCT ON (conversation_id)
        conversation_id, btrim(regexp_replace(content, '\s+', ' ', 'g')) AS text
    FROM messages
    WHERE role = 'user'
    ORDER BY conversation_id, created_at, id
) m
WHERE m.conversation_id = c.id AND c.title IS NULL AND m.text <> '';

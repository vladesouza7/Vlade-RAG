-- Liga o grafo numa pasta existente (o RAG valida a config ao ler).
-- Troque <kb> pelo slug da pasta.
UPDATE knowledge_bases
SET config = config || '{"graph": {"enabled": true, "provider": "openrouter",
     "model": "openai/gpt-4o-mini", "mode": "hybrid", "top_k": 40,
     "max_chunks_per_document": 2000}}'::jsonb
WHERE slug = '<kb>';

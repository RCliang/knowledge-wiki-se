"""kwiki: self-hosted port of anthropics/claude-quickstarts managed-agents/knowledge-wiki.

Distills a document corpus once into a Markdown knowledge wiki (provenance on every fact,
conflicts kept as conflicts), driven by a deterministic asyncio pipeline and any
OpenAI-compatible model server (vLLM / SGLang / Ollama ...).
"""

__version__ = "0.1.0"

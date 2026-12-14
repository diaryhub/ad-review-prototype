"""규정 문서 RAG: LangChain + Chroma.

임베딩은 API 키가 있으면 OpenAI 호환 임베딩(OpenAI 또는 Gemini), 없으면 글자 n-gram 해시 임베딩을 쓴다.
해시 임베딩은 의미를 이해하지 못하지만, 한국어 문구와 조항이 같은 표현('최고금리', '원금')을 공유하는
경우가 많아 오프라인 시연에는 충분하다.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from functools import lru_cache

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from openai import OpenAI

from review.config import DATA, ROOT, Settings

log = logging.getLogger(__name__)
REG_PATH = DATA / "regulations.json"


class HashNgramEmbeddings(Embeddings):
    """글자 2~3-gram을 해시해 고정 길이 벡터로 만든다 (외부 호출 없음)."""

    name = "local-ngram"

    def __init__(self, dim: int = 2048):
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for word in re.findall(r"[가-힣A-Za-z0-9%]+", text):
            padded = f" {word} "
            for n in (2, 3):
                for i in range(len(padded) - n + 1):
                    h = int(hashlib.md5(padded[i:i + n].encode()).hexdigest(), 16)
                    vec[h % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class OpenAICompatEmbeddings(Embeddings):
    """OpenAI 호환 /embeddings 엔드포인트 (OpenAI, Gemini)."""

    def __init__(self, model: str, api_key: str, base_url: str | None):
        self.name = model
        self.model = model
        self.client = OpenAI(api_key=api_key, base_url=base_url)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 50):
            resp = self.client.embeddings.create(model=self.model, input=texts[i:i + 50])
            out.extend(d.embedding for d in resp.data)
        return out

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


@lru_cache(maxsize=1)
def load_clauses() -> dict[str, dict]:
    with REG_PATH.open(encoding="utf-8") as f:
        return {c["id"]: c for c in json.load(f)["clauses"]}


def _corpus_hash() -> str:
    return hashlib.sha1(REG_PATH.read_bytes()).hexdigest()[:8]


class RegulationIndex:
    def __init__(self, settings: Settings):
        self.embeddings: Embeddings = HashNgramEmbeddings()
        if settings.embed_model and settings.api_key:
            self.embeddings = OpenAICompatEmbeddings(settings.embed_model, settings.api_key, settings.base_url)
        self.store = self._open(self.embeddings)

    @property
    def embedding_name(self) -> str:
        return getattr(self.embeddings, "name", "unknown")

    def _open(self, emb: Embeddings) -> Chroma:
        safe = re.sub(r"[^A-Za-z0-9._-]", "-", getattr(emb, "name", "emb"))
        store = Chroma(
            collection_name=f"regs-{safe}-{_corpus_hash()}",
            embedding_function=emb,
            persist_directory=str(ROOT / ".chroma"),
            collection_metadata={"hnsw:space": "cosine"},
        )
        if not store.get(limit=1)["ids"]:
            clauses = list(load_clauses().values())
            docs = [Document(page_content=f"[{c['source']}] {c['title']}: {c['text']}",
                             metadata={"id": c["id"], "source": c["source"], "title": c["title"]})
                    for c in clauses]
            try:
                store.add_documents(docs, ids=[c["id"] for c in clauses])
                log.info("규정 %d개를 색인했습니다 (%s)", len(docs), getattr(emb, "name", ""))
            except Exception:
                if isinstance(emb, HashNgramEmbeddings):
                    raise
                log.exception("임베딩 API 실패 → 로컬 n-gram 임베딩으로 전환")
                self.embeddings = HashNgramEmbeddings()
                return self._open(self.embeddings)
        return store

    def search(self, query: str, k: int = 5) -> list[dict]:
        """[{id, source, title, text, score}] — score는 코사인 유사도(높을수록 가까움)."""
        clauses = load_clauses()
        hits = self.store.similarity_search_with_score(query, k=k)
        out = []
        for doc, distance in hits:
            c = clauses.get(doc.metadata["id"])
            if c:
                out.append({**c, "score": round(1 - float(distance), 3)})
        return out

from functools import lru_cache

import httpx
from fastembed import SparseTextEmbedding, TextEmbedding

from backend.config import settings
from backend.passages import model_dir

PATH = "/collections/document_chunks/points"


@lru_cache
def encoders():
    common = {
        "threads": 2,
        "local_files_only": True,
        "cache_dir": str(settings().model_cache_dir),
    }
    return (
        TextEmbedding(
            "BAAI/bge-small-en-v1.5",
            specific_model_path=str(model_dir("dense")),
            **common,
        ),
        SparseTextEmbedding(
            "Qdrant/bm25", specific_model_path=str(model_dir("bm25")), **common
        ),
    )


def request(method, path, body):
    cfg = settings()
    with httpx.Client(
        base_url=cfg.qdrant_url,
        headers={"api-key": cfg.qdrant_api_key.get_secret_value()},
        trust_env=False,
        timeout=20,
    ) as client:
        r = client.request(method, path, json=body)
        r.raise_for_status()
        return r.json()["result"]


def sparse(value):
    return {"indices": value.indices.tolist(), "values": value.values.tolist()}


def match(key, value):
    return {"key": key, "match": {"value": value}}


def publish(chunks, owner, doc, version):
    dense, bm25 = encoders()
    for offset in range(0, len(chunks), 32):
        batch = chunks[offset : offset + 32]
        texts = [c["body"] for c in batch]
        points = [
            {
                "id": c["id"],
                "vector": {"dense": vec.tolist(), "bm25": sparse(terms)},
                "payload": {
                    "owner_id": str(owner),
                    "document_id": str(doc),
                    "version": version,
                    "chunk_id": c["id"],
                    "locator": c["locator"],
                },
            }
            for c, vec, terms in zip(
                batch,
                dense.passage_embed(texts),
                bm25.passage_embed(texts),
                strict=True,
            )
        ]
        request("PUT", PATH + "?wait=true", {"points": points})
    count = request(
        "POST",
        PATH + "/count",
        {
            "exact": True,
            "filter": {
                "must": [
                    match("owner_id", str(owner)),
                    match("document_id", str(doc)),
                    match("version", version),
                ]
            },
        },
    )
    if count["count"] != len(chunks):
        raise RuntimeError("index_count_mismatch")


def search(question, owner, versions, *, dense_only=False, limit=5):
    if not versions:
        return []
    dense, bm25 = encoders()
    filters = {
        "must": [
            match("owner_id", str(owner)),
            {
                "should": [
                    {"must": [match("document_id", str(d)), match("version", v)]}
                    for d, v in versions
                ]
            },
        ]
    }
    if dense_only:
        hits = request(
            "POST",
            PATH + "/query",
            {
                "using": "dense",
                "query": next(dense.query_embed(question)).tolist(),
                "filter": filters,
                "limit": limit,
            },
        )
        return [row["id"] for row in hits["points"]]
    branches = [
        {"using": "dense", "query": next(dense.query_embed(question)).tolist()},
        {"using": "bm25", "query": sparse(next(bm25.query_embed(question)))},
    ]
    result = request(
        "POST",
        PATH + "/query",
        {
            "prefetch": [
                {**branch, "filter": filters, "limit": 20} for branch in branches
            ],
            "query": {"fusion": "rrf"},
            "filter": filters,
            "limit": limit,
            "with_payload": False,
            "with_vector": False,
        },
    )
    return [row["id"] for row in result["points"]]


def purge(owner, doc):
    request(
        "POST",
        PATH + "/delete?wait=true",
        {
            "filter": {
                "must": [match("owner_id", str(owner)), match("document_id", str(doc))]
            }
        },
    )

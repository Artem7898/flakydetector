"""Local case retrieval for one authorized workspace and repository at a time."""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Literal, Self
from uuid import uuid4

from pydantic import Field, model_validator

from flakydetector.intelligence.evaluation import Hash, Identity, read_rows
from flakydetector.intelligence.repairs import Receipt, load
from flakydetector.models.domain import ValueModel
from flakydetector.reporting.findings import digest
from flakydetector.security.privacy import redact


class Scope(ValueModel):
    workspace: Identity
    repo: Identity


class Card(ValueModel):
    receipt: Receipt
    symptom: str = Field(min_length=4, max_length=2000)
    resolution: str = Field(min_length=4, max_length=2000)
    curator: Identity

    @model_validator(mode="after")
    def checked(self) -> Self:
        if (
            self.receipt.status != "verified"
            or not self.symptom.strip()
            or not self.resolution.strip()
        ):
            raise ValueError("Only reviewed, verified repairs belong to this collection")
        if self.symptom != redact(self.symptom) or self.resolution != redact(self.resolution):
            raise ValueError("Curate the card without sensitive data")
        return self

    @property
    def identity(self) -> str:
        return self.receipt.comparison.plan.identity

    @property
    def scope(self) -> Scope:
        p = self.receipt.comparison.plan.proposal
        return Scope(workspace=p.workspace, repo=p.repo)


class Collection(ValueModel):
    version: Literal["char-tfidf-v1"] = "char-tfidf-v1"
    scope: Scope
    cards: tuple[Card, ...]
    reopened: frozenset[Hash] = frozenset()

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        ids = {card.identity for card in self.cards}
        if (
            len(ids) != len(self.cards)
            or ids & self.reopened
            or any(card.scope != self.scope for card in self.cards)
        ):
            raise ValueError("Duplicate, reopened or foreign case")
        return self


class Query(ValueModel):
    split: Literal["test"]
    scope: Scope
    text: str = Field(min_length=3, max_length=2000)
    relevant: frozenset[Hash] = Field(min_length=1)


def index_path(root: Path, scope: Scope) -> Path:
    return root / (digest(scope.model_dump()) + ".json")


def read_index(root: Path, scope: Scope) -> Collection:
    path = index_path(root, scope)
    if not path.exists():
        return Collection(scope=scope, cards=())
    collection = load(path, Collection)
    if collection.scope != scope:
        raise ValueError("Collection scope mismatch")
    return collection


def rebuild(root: Path, scope: Scope, cards: list[Card], updates: list[Receipt]) -> Collection:
    old = read_index(root, scope)
    revoked = set(old.reopened)
    # A plan can be run more than once. A different verified run of the same
    # plan is not the evidence the curator accepted for this card.
    originals = {card.identity: card.receipt.comparison for card in cards}
    originals.update((card.identity, card.receipt.comparison) for card in old.cards)
    for receipt in updates:
        plan = receipt.comparison.plan
        if receipt.status != "reopened" or (plan.proposal.workspace, plan.proposal.repo) != (
            scope.workspace,
            scope.repo,
        ):
            raise ValueError("Expect scoped recurrence receipts")
        original = originals.get(plan.identity)
        if plan.identity not in revoked and (
            original is None or set(original.trials) != set(receipt.comparison.trials)
        ):
            raise ValueError("Recurrence does not match the original verified receipt")
        revoked.add(plan.identity)
    if not cards and not updates:
        raise ValueError("No verified cards. Active index unchanged")
    selected = cards if cards else list(old.cards)
    if any(card.scope != scope for card in selected):
        raise ValueError("Cannot mix workspaces or repositories")
    collection = Collection(
        scope=scope,
        cards=tuple(c for c in selected if c.identity not in revoked),
        reopened=frozenset(revoked),
    )
    root.mkdir(parents=True, exist_ok=True)
    temp = root / (uuid4().hex + ".tmp")
    temp.write_text(collection.model_dump_json(), encoding="utf-8")
    temp.replace(index_path(root, scope))
    return collection


def terms(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def grams(text: str) -> Counter[str]:
    return Counter(
        token[i : i + 3] for w in terms(text) for token in [" " + w + " "] for i in range(len(w))
    )


def rank(collection: Collection, text: str, *, baseline: bool = False) -> list[tuple[Card, float]]:
    words = set(terms(text))
    if not words:
        raise ValueError("A query needs words")
    documents = [grams(c.symptom) for c in collection.cards]
    df = Counter(token for document in documents for token in document)

    def vector(counts: Counter[str]) -> dict[str, float]:
        weights = {
            term: n * (1 + math.log((1 + len(documents)) / (1 + df[term])))
            for term, n in counts.items()
        }
        length = math.sqrt(sum(w * w for w in weights.values())) or 1
        return {term: w / length for term, w in weights.items()}

    query = vector(grams(text))
    pairs: list[tuple[Card, float]] = []
    for card, document in zip(collection.cards, documents, strict=True):
        if baseline:
            other = set(terms(card.symptom))
            score = len(other & words) / len(other | words)
        else:
            score = sum(query.get(term, 0) * w for term, w in vector(document).items())
        if score > 0:
            pairs.append((card, score))
    return sorted(pairs, key=lambda row: (-row[1], row[0].identity))


def evaluate(collection: Collection, queries: list[Query], k: int) -> dict[str, object]:
    known = {c.identity for c in collection.cards}
    indexed = {tuple(terms(c.symptom)) for c in collection.cards}
    if (
        not queries
        or len({tuple(terms(q.text)) for q in queries}) != len(queries)
        or any(
            q.scope != collection.scope
            or not q.relevant <= known
            or tuple(terms(q.text)) in indexed
            for q in queries
        )
    ):
        raise ValueError("Need unique held-out queries and scoped relevance judgments")

    def measure(baseline: bool) -> dict[str, float]:
        recall = mrr = 0.0
        for q in queries:
            hits = [card.identity for card, _ in rank(collection, q.text, baseline=baseline)[:k]]
            recall += len(q.relevant.intersection(hits)) / len(q.relevant)
            mrr += next((1 / i for i, identity in enumerate(hits, 1) if identity in q.relevant), 0)
        return {"recall_at_k": recall / len(queries), "mrr_at_k": mrr / len(queries)}

    return {
        "k": k,
        "queries": len(queries),
        "word_jaccard": measure(True),
        "char_tfidf": measure(False),
    }


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    card = sub.add_parser("curate")
    card.add_argument("--receipt", type=Path, required=True)
    for field in ("symptom", "resolution", "curator"):
        card.add_argument("--" + field, required=True)
    for action in ("build", "search", "evaluate"):
        command = sub.add_parser(action)
        command.add_argument("--root", type=Path, required=True)
        command.add_argument("--workspace", required=True)
        command.add_argument("--repo", required=True)
        if action == "build":
            command.add_argument("--card", type=Path, action="append", default=[])
            command.add_argument("--reopened", type=Path, action="append", default=[])
        else:
            command.add_argument("-k", type=int, choices=range(1, 51), default=5)
            if action == "search":
                command.add_argument("--query", required=True)
                command.add_argument("--context", action="store_true")
            else:
                command.add_argument("--queries", type=Path, required=True)
    args = cli.parse_args()
    try:
        if args.action == "curate":
            print(
                Card(
                    receipt=load(args.receipt, Receipt),
                    symptom=args.symptom,
                    resolution=args.resolution,
                    curator=args.curator,
                ).model_dump_json()
            )
            return
        scope = Scope(workspace=args.workspace, repo=args.repo)
        if args.action == "build":
            collection = rebuild(
                args.root,
                scope,
                [load(path, Card) for path in args.card],
                [load(path, Receipt) for path in args.reopened],
            )
            print(json.dumps({"verified": len(collection.cards)}))
            return
        collection = read_index(args.root, scope)
        if args.action == "evaluate":
            print(json.dumps(evaluate(collection, read_rows(args.queries, Query), args.k)))
            return
        hits = rank(collection, args.query)[: args.k]
        if args.context:
            print(
                json.dumps(
                    {"repair:" + c.identity: c.symptom + "\n" + c.resolution for c, _ in hits}
                )
            )
        else:
            print(
                json.dumps(
                    {
                        "available": bool(collection.cards),
                        "advisory": True,
                        "results": [
                            {
                                "id": c.identity,
                                "similarity": v,
                                "symptom": c.symptom,
                                "resolution": c.resolution,
                                "revision": c.receipt.comparison.plan.patched,
                            }
                            for c, v in hits
                        ],
                    }
                )
            )
    except (ValueError, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()

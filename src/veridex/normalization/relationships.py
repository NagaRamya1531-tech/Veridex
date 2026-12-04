from collections import defaultdict
from uuid import UUID

from .contracts import DocumentRelationship


def validate_relationships(
    edges: list[DocumentRelationship], documents: dict[UUID, UUID]
) -> None:
    identities = set()
    pairs = set()
    children: dict[UUID, set[UUID]] = defaultdict(set)
    for edge in edges:
        source, target = edge.source_document, edge.target_document
        pair = (source, target, edge.kind)
        if (
            edge.id in identities
            or pair in pairs
            or source == target
            or documents.get(source) != edge.corpus_id
            or documents.get(target) != edge.corpus_id
        ):
            raise ValueError("invalid relationship identity or endpoint")
        identities.add(edge.id)
        pairs.add(pair)
        if edge.kind == "parent_of":
            children[source].add(target)
    pending = {node: 0 for node in documents}
    for targets in children.values():
        for target in targets:
            pending[target] += 1
    roots = [node for node, count in pending.items() if count == 0]
    visited = 0
    while roots:
        node = roots.pop()
        visited += 1
        for target in children.get(node, ()):
            pending[target] -= 1
            if pending[target] == 0:
                roots.append(target)
    if visited != len(documents):
        raise ValueError("cyclic parent relationship")

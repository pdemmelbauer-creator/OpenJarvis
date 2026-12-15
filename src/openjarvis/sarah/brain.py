"""Second Brain — a local knowledge graph with full-text search.

Every captured thought becomes a *node* (note, person, project, idea, fact,
task, place).  Nodes are linked automatically via ``[[wiki links]]`` and
``#tags`` in their text, and manually via :meth:`SecondBrain.link`.
Search uses SQLite FTS5 with BM25 ranking, so it is fast and fully offline.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

NODE_KINDS = ("note", "person", "project", "idea", "fact", "task", "place")

_WIKI_RE = re.compile(r"\[\[([^\[\]]{1,120})\]\]")
_TAG_RE = re.compile(r"(?<![\w#])#([\wäöüÄÖÜß][\w\-äöüÄÖÜß]{0,40})")


@dataclass
class Node:
    id: str
    title: str
    body: str = ""
    kind: str = "note"
    tags: List[str] = field(default_factory=list)
    source: str = "manual"
    importance: float = 0.5
    created_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _default_path() -> str:
    path = Path.home() / ".openjarvis" / "sarah_brain.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def extract_tags(text: str) -> List[str]:
    return sorted({t.lower() for t in _TAG_RE.findall(text or "")})


def extract_wiki_links(text: str) -> List[str]:
    return [m.strip() for m in _WIKI_RE.findall(text or "") if m.strip()]


def _fts_query(query: str) -> str:
    """Turn free text into a safe FTS5 prefix query."""
    words = re.findall(r"[\wäöüÄÖÜß]+", query or "")
    return " OR ".join(f'"{w}"*' for w in words[:12])


class SecondBrain:
    """Thread-safe SQLite knowledge graph."""

    def __init__(self, db_path: str = "") -> None:
        self._db_path = db_path or _default_path()
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    # ------------------------------------------------------------------ schema
    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS nodes (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL DEFAULT 'note',
                    tags TEXT NOT NULL DEFAULT '[]',
                    source TEXT NOT NULL DEFAULT 'manual',
                    importance REAL NOT NULL DEFAULT 0.5,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_nodes_title
                    ON nodes(lower(title));
                CREATE TABLE IF NOT EXISTS edges (
                    src TEXT NOT NULL,
                    dst TEXT NOT NULL,
                    relation TEXT NOT NULL DEFAULT 'related',
                    weight REAL NOT NULL DEFAULT 1.0,
                    PRIMARY KEY (src, dst, relation)
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS nodes_fts USING fts5(
                    id UNINDEXED, title, body, tags
                );
                """
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ----------------------------------------------------------------- helpers
    @staticmethod
    def _row_to_node(row: sqlite3.Row) -> Node:
        return Node(
            id=row["id"],
            title=row["title"],
            body=row["body"],
            kind=row["kind"],
            tags=json.loads(row["tags"] or "[]"),
            source=row["source"],
            importance=row["importance"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _find_by_title(self, title: str) -> Optional[Node]:
        row = self._conn.execute(
            "SELECT * FROM nodes WHERE lower(title) = lower(?)", (title.strip(),)
        ).fetchone()
        return self._row_to_node(row) if row else None

    def _insert(self, node: Node) -> None:
        self._conn.execute(
            "INSERT INTO nodes VALUES (?,?,?,?,?,?,?,?,?)",
            (
                node.id,
                node.title,
                node.body,
                node.kind,
                json.dumps(node.tags),
                node.source,
                node.importance,
                node.created_at,
                node.updated_at,
            ),
        )
        self._conn.execute(
            "INSERT INTO nodes_fts(id, title, body, tags) VALUES (?,?,?,?)",
            (node.id, node.title, node.body, " ".join(node.tags)),
        )

    def _link_raw(self, src: str, dst: str, relation: str, weight: float) -> None:
        if src == dst:
            return
        self._conn.execute(
            "INSERT INTO edges(src, dst, relation, weight) VALUES (?,?,?,?) "
            "ON CONFLICT(src, dst, relation) DO UPDATE SET weight = weight + ?",
            (src, dst, relation, weight, weight),
        )

    # --------------------------------------------------------------------- API
    def capture(
        self,
        title: str,
        body: str = "",
        *,
        kind: str = "note",
        tags: Optional[List[str]] = None,
        source: str = "manual",
        importance: float = 0.5,
    ) -> Node:
        """Store a thought. Existing titles are merged instead of duplicated."""
        title = (title or "").strip()
        if not title:
            raise ValueError("title must not be empty")
        if kind not in NODE_KINDS:
            raise ValueError(f"kind must be one of {NODE_KINDS}")
        all_tags = sorted(
            {t.lower().lstrip("#") for t in (tags or [])} | set(extract_tags(body))
        )
        now = time.time()
        with self._lock, self._conn:
            existing = self._find_by_title(title)
            if existing:
                merged_body = existing.body
                if body and body not in existing.body:
                    merged_body = f"{existing.body}\n\n{body}".strip()
                merged_tags = sorted(set(existing.tags) | set(all_tags))
                # A stub created by a [[link]] adopts the real kind on capture.
                if existing.source == "auto-link":
                    existing.kind, existing.source = kind, source
                self._conn.execute(
                    "UPDATE nodes SET body=?, tags=?, importance=?, updated_at=?, "
                    "kind=?, source=? WHERE id=?",
                    (
                        merged_body,
                        json.dumps(merged_tags),
                        max(existing.importance, importance),
                        now,
                        existing.kind,
                        existing.source,
                        existing.id,
                    ),
                )
                self._conn.execute(
                    "UPDATE nodes_fts SET body=?, tags=? WHERE id=?",
                    (merged_body, " ".join(merged_tags), existing.id),
                )
                node = existing
                node.body, node.tags, node.updated_at = merged_body, merged_tags, now
            else:
                node = Node(
                    id=uuid.uuid4().hex[:12],
                    title=title,
                    body=body,
                    kind=kind,
                    tags=all_tags,
                    source=source,
                    importance=max(0.0, min(1.0, importance)),
                    created_at=now,
                    updated_at=now,
                )
                self._insert(node)

            # Auto-link: [[wiki links]] create (stub) nodes and edges.
            for ref in extract_wiki_links(body):
                target = self._find_by_title(ref)
                if target is None:
                    target = Node(
                        id=uuid.uuid4().hex[:12],
                        title=ref,
                        kind="note",
                        source="auto-link",
                        importance=0.3,
                        created_at=now,
                        updated_at=now,
                    )
                    self._insert(target)
                self._link_raw(node.id, target.id, "mentions", 1.0)

            # Auto-link: shared tags create weak "related" edges.
            for tag in node.tags:
                rows = self._conn.execute(
                    "SELECT n.id FROM nodes_fts f JOIN nodes n ON n.id = f.id "
                    "WHERE nodes_fts MATCH ? AND n.id != ? LIMIT 25",
                    (f'tags:"{tag}"', node.id),
                ).fetchall()
                for r in rows:
                    self._link_raw(node.id, r["id"], "shares-tag", 0.5)
        return node

    def get(self, node_id: str) -> Optional[Node]:
        row = self._conn.execute(
            "SELECT * FROM nodes WHERE id=?", (node_id,)
        ).fetchone()
        return self._row_to_node(row) if row else None

    def delete(self, node_id: str) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM nodes WHERE id=?", (node_id,))
            self._conn.execute("DELETE FROM nodes_fts WHERE id=?", (node_id,))
            self._conn.execute(
                "DELETE FROM edges WHERE src=? OR dst=?", (node_id, node_id)
            )
            return cur.rowcount > 0

    def link(self, src: str, dst: str, relation: str = "related") -> None:
        if not self.get(src) or not self.get(dst):
            raise KeyError("both nodes must exist")
        with self._lock, self._conn:
            self._link_raw(src, dst, relation, 1.0)

    def search(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        q = _fts_query(query)
        if not q:
            return []
        rows = self._conn.execute(
            "SELECT n.*, bm25(nodes_fts, 0, 5.0, 1.0, 2.0) AS score, "
            "snippet(nodes_fts, 2, '«', '»', '…', 12) AS snip "
            "FROM nodes_fts JOIN nodes n ON n.id = nodes_fts.id "
            "WHERE nodes_fts MATCH ? ORDER BY score LIMIT ?",
            (q, limit),
        ).fetchall()
        out = []
        for r in rows:
            d = self._row_to_node(r).to_dict()
            d["snippet"] = r["snip"]
            d["score"] = round(-r["score"], 3)
            out.append(d)
        return out

    def recent(self, limit: int = 20) -> List[Node]:
        rows = self._conn.execute(
            "SELECT * FROM nodes ORDER BY updated_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [self._row_to_node(r) for r in rows]

    def neighbors(self, node_id: str) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT e.relation, e.weight, n.* FROM edges e "
            "JOIN nodes n ON n.id = CASE WHEN e.src=? THEN e.dst ELSE e.src END "
            "WHERE e.src=? OR e.dst=? ORDER BY e.weight DESC",
            (node_id, node_id, node_id),
        ).fetchall()
        return [
            {
                **self._row_to_node(r).to_dict(),
                "relation": r["relation"],
                "weight": r["weight"],
            }
            for r in rows
        ]

    def graph(self, limit: int = 200) -> Dict[str, Any]:
        nodes = self.recent(limit)
        ids = {n.id for n in nodes}
        edges = [
            {
                "source": r["src"],
                "target": r["dst"],
                "relation": r["relation"],
                "weight": r["weight"],
            }
            for r in self._conn.execute("SELECT * FROM edges").fetchall()
            if r["src"] in ids and r["dst"] in ids
        ]
        degree: Dict[str, int] = {}
        for e in edges:
            degree[e["source"]] = degree.get(e["source"], 0) + 1
            degree[e["target"]] = degree.get(e["target"], 0) + 1
        return {
            "nodes": [
                {
                    "id": n.id,
                    "title": n.title,
                    "kind": n.kind,
                    "importance": n.importance,
                    "degree": degree.get(n.id, 0),
                }
                for n in nodes
            ],
            "edges": edges,
        }

    def context_for(self, text: str, limit: int = 5) -> str:
        """Compact recall block to inject into an LLM prompt."""
        hits = self.search(text, limit=limit)
        if not hits:
            return ""
        lines = [f"- [{h['kind']}] {h['title']}: {h['body'][:240]}" for h in hits]
        return "Relevant memories from the second brain:\n" + "\n".join(lines)

    def stats(self) -> Dict[str, Any]:
        total = self._conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
        edges = self._conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
        kinds = {
            r[0]: r[1]
            for r in self._conn.execute(
                "SELECT kind, COUNT(*) FROM nodes GROUP BY kind"
            ).fetchall()
        }
        return {"nodes": total, "edges": edges, "kinds": kinds}

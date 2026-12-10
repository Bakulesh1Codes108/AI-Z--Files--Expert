import json
import tempfile
import unittest
from pathlib import Path

from aifm.graph import build_graph, render_memory_md, write_graph_and_memory
from aifm.scanner import scan_directory


class TestGraph(unittest.TestCase):
    def test_graph_creates_file_category_topic_duplicate_nodes_and_reference_edges(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "notes.md").write_text("See [helper](helper.py) for details.\n", encoding="utf-8")
            (root / "helper.py").write_text("def run():\n    pass\n", encoding="utf-8")
            (root / "main.py").write_text("import helper\n", encoding="utf-8")
            (root / "dup_a.txt").write_bytes(b"same-data")
            (root / "dup_b.txt").write_bytes(b"same-data")

            scan = scan_directory(root)
            public_files = [
                dict(f, topic="Code-Projects", description="Sample", tags=[], nsfw=False, encrypted=False)
                for f in scan["files"]
            ]

            graph = build_graph(public_files, scan["duplicates"], scan["hard_links"], root)
            node_types = {n["type"] for n in graph["nodes"]}
            edge_types = {e["type"] for e in graph["edges"]}
            self.assertTrue({"file", "category", "topic", "duplicate_group"}.issubset(node_types))
            self.assertTrue({"belongs_to", "in_topic", "duplicate_of", "references"}.issubset(edge_types))

            ref_edges = [e for e in graph["edges"] if e["type"] == "references"]
            self.assertGreaterEqual(len(ref_edges), 2)

    def test_graph_and_memory_strictly_exclude_nsfw_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "public.md").write_text("# Safe Guide\n", encoding="utf-8")
            scan = scan_directory(root)
            safe = dict(scan["files"][0], topic="Documents", description="Safe Guide", tags=[], nsfw=False, encrypted=False)
            nsfw = {"id": "f_bad", "path": "nsfw_secret.jpg", "category": "images", "topic": "Private", "nsfw": True}

            with self.assertRaises(PermissionError):
                build_graph([safe, nsfw], [], [], root)

            graph_path, md_path = write_graph_and_memory(scan, [safe], vault_count=2, root=root)
            self.assertTrue(graph_path.is_file())
            self.assertTrue(md_path.is_file())
            md = md_path.read_text(encoding="utf-8")
            self.assertIn("Vaulted (NSFW/Private Locked):** 2", md)
            self.assertNotIn("nsfw_secret.jpg", md)
            loaded = json.loads(graph_path.read_text(encoding="utf-8"))
            self.assertEqual(len([n for n in loaded["nodes"] if n["type"] == "file"]), 1)

    def test_graph_filters_hard_linked_nsfw_sibling_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "public.md").write_text("# Safe\n", encoding="utf-8")
            safe = {"id": "f_1", "path": "public.md", "category": "docs", "topic": "Documents", "nsfw": False}
            hard_links = [{"inode": "1:99", "paths": ["nsfw_sibling.md", "public.md"]}]
            graph = build_graph([safe], [], hard_links, root)
            self.assertEqual(graph["hard_links"], [{"inode": "1:99", "paths": ["public.md"]}])


if __name__ == "__main__":
    unittest.main()

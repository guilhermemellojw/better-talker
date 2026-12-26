#!/usr/bin/env python3
"""Testes host-only da M4: modo --kernel, cache por hash e página seletiva."""
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import coord_checkpoint as cc


def make_docs(changed_index=None):
    docs = []
    for index, name in enumerate(cc.GOVERNANCE_DOCS):
        text = f"# {name}\n\n## Seção um\nconteúdo {index}\n"
        if index == changed_index:
            text += "linha nova\n"
        raw = text.encode("utf-8")
        docs.append({"path": f"docs/{name}",
                     "blob_sha": hashlib.sha1(
                         f"blob {len(raw)}\0".encode("ascii") + raw).hexdigest(),
                     "mode": "100644", "type": "blob", "status": "verified",
                     "git_sha_verified": True, "text": text})
    return docs


def make_snapshot(changed_index=None):
    snapshot = cc._make_context_snapshot("a" * 40, make_docs(changed_index))
    return {**snapshot, "mode": "context", "query_count": 0, "external_calls": 0,
            "documents_complete": True}


class KernelModeTest(unittest.TestCase):
    def setUp(self):
        self._old = (cc.CONTEXT_CACHE, cc.build_context, cc.verify_script)
        self._td = tempfile.TemporaryDirectory()
        os.chmod(self._td.name, 0o700)
        cc.CONTEXT_CACHE = os.path.join(self._td.name, "context.json")
        cc.verify_script = lambda require_clean=False: {"ok": True, "git_clean": True}

    def tearDown(self):
        cc.CONTEXT_CACHE, cc.build_context, cc.verify_script = self._old
        self._td.cleanup()

    def test_kernel_fixture_emite_kernel_e_hashes(self):
        result = cc.build_kernel(fixture=True)
        self.assertEqual(result["mode"], "kernel")
        self.assertTrue(result["documents_complete"])
        self.assertIn("AGENT_KERNEL", result["kernel"]["text"])
        self.assertEqual(len(result["documents"]), len(cc.GOVERNANCE_DOCS))
        for doc in result["documents"]:
            self.assertEqual(len(doc["content_sha256"]), 64)
            self.assertTrue(doc["sections"])

    def test_hash_inalterado_nao_rele_e_mudado_so_aquele(self):
        cc.build_context = lambda fixture=False: make_snapshot()
        first = cc.build_kernel()
        self.assertEqual(len(first["changed_documents"]), len(cc.GOVERNANCE_DOCS))

        second = cc.build_kernel()
        self.assertEqual(second["changed_documents"], [])
        self.assertEqual(len(second["unchanged_documents"]), len(cc.GOVERNANCE_DOCS))

        cc.build_context = lambda fixture=False: make_snapshot(changed_index=1)
        third = cc.build_kernel()
        self.assertEqual(third["changed_documents"],
                         [f"docs/{cc.GOVERNANCE_DOCS[1]}"])

    def test_pagina_seletiva_sem_mover_cursor(self):
        cc.build_context = lambda fixture=False: make_snapshot()
        cc.build_kernel()
        output = io.StringIO()
        self.assertTrue(cc.emit_context_page(2, json_output=True, stdout=output))
        page = json.loads(output.getvalue())
        self.assertEqual(page["page_number"], 2)
        self.assertTrue(page["selective"])
        self.assertFalse(page["cursor_moved"])
        self.assertEqual(cc._read_context_cache()["next_index"], 0)

    def test_pagina_fora_do_intervalo_falha(self):
        cc.build_context = lambda fixture=False: make_snapshot()
        cc.build_kernel()
        output = io.StringIO()
        self.assertFalse(cc.emit_context_page(999, json_output=True, stdout=output))

    def test_paginas_de_200_linhas(self):
        self.assertEqual(cc.CONTEXT_PAGE_MAX_LINES, 200)
        text = "".join(f"linha {n}\n" for n in range(450))
        pages = cc._paginate_context_text(text)
        self.assertTrue(all(len(p.splitlines()) <= 200 for p in pages))
        self.assertLessEqual(len(pages), 3)


if __name__ == "__main__":
    unittest.main()

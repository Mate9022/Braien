import tempfile
import unittest
from pathlib import Path

from braien.tools.notes import NoteStore


class NoteStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.path = Path(self.temporary_directory.name) / "nested" / "notes.json"
        self.store = NoteStore(self.path)

    def test_notes_persist_and_search_without_case_sensitivity(self) -> None:
        note = self.store.add("Pénteken lesz a megbeszélés")
        reopened = NoteStore(self.path)

        self.assertEqual(len(reopened.read()), 1)
        self.assertEqual(reopened.search("PÉNTEKEN")[0]["id"], note["id"])

    def test_delete_removes_only_the_matching_note(self) -> None:
        keep = self.store.add("maradjon")
        remove = self.store.add("törlendő")

        self.assertTrue(self.store.delete(remove["id"]))
        self.assertFalse(self.store.delete(remove["id"]))
        self.assertEqual([note["id"] for note in self.store.read()], [keep["id"]])

    def test_rejects_empty_notes_and_searches(self) -> None:
        with self.assertRaisesRegex(ValueError, "Üres jegyzet"):
            self.store.add("   ")
        with self.assertRaisesRegex(ValueError, "keresendő"):
            self.store.search(" ")


if __name__ == "__main__":
    unittest.main()

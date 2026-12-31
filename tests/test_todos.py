import tempfile
import unittest
from pathlib import Path

from braien.tools.todos import (
    AddTodoTool,
    CompleteTodoTool,
    DeleteTodoTool,
    ListTodosTool,
    TodoStore,
)


class TodoStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.store = TodoStore(Path(self.temporary_directory.name) / "todos.json")

    def test_todos_persist_and_can_be_completed_and_deleted(self) -> None:
        added = self.store.add("Készítsd el a bemutatót")
        reopened = TodoStore(self.store.path)

        self.assertEqual(reopened.list_todos()[0]["text"], "Készítsd el a bemutatót")
        self.assertEqual(reopened.complete(str(added["id"]))["done"], True)
        self.assertEqual(reopened.list_todos(), [])
        self.assertTrue(reopened.list_todos(include_completed=True)[0]["done"])
        self.assertTrue(reopened.delete(str(added["id"])))
        self.assertEqual(reopened.list_todos(include_completed=True), [])

    def test_rejects_empty_or_oversized_todos(self) -> None:
        with self.assertRaises(ValueError):
            self.store.add("   ")
        with self.assertRaises(ValueError):
            self.store.add("x" * 501)

    def test_todo_tools_expose_local_crud(self) -> None:
        added = AddTodoTool(self.store).execute({"text": "Vásárolj kenyeret"})
        todo_id = added.rsplit(" ", 1)[-1].rstrip(").")

        self.assertIn("Vásárolj kenyeret", ListTodosTool(self.store).execute({}))
        self.assertIn("Készre jelöltem", CompleteTodoTool(self.store).execute({"todo_id": todo_id}))
        self.assertIn("Töröltem", DeleteTodoTool(self.store).execute({"todo_id": todo_id}))


if __name__ == "__main__":
    unittest.main()

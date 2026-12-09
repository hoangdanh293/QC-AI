import unittest
from unittest.mock import MagicMock

from core import drive_manager


class DummyConn:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class TestDriveRetry(unittest.TestCase):
    def test_search_files_global_recovers_from_winerror_10054(self):
        conn = DummyConn()
        mock_http = MagicMock()
        mock_http.http.connections = {"https:www.googleapis.com:443": conn}

        mock_service = MagicMock()
        mock_service._http = mock_http

        req_fail = MagicMock()
        err_10054 = ConnectionResetError(
            10054, "[WinError 10054] An existing connection was forcibly closed by the remote host"
        )
        req_fail.execute.side_effect = err_10054

        req_ok = MagicMock()
        req_ok.execute.return_value = {
            "files": [{"id": "f1", "name": "L00694_Test.docx", "parents": ["root"]}]
        }

        mock_service.files.return_value.list.side_effect = [req_fail, req_ok]

        results = drive_manager.search_files_global(mock_service, "root", name_query="L00694")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["name"], "L00694_Test.docx")
        self.assertTrue(conn.closed)
        self.assertEqual(len(mock_http.http.connections), 0)

    def test_list_folders_recovers_from_transient_socket_error(self):
        mock_service = MagicMock()
        mock_service._http = MagicMock()
        mock_service._http.http.connections = {}

        req_fail = MagicMock()
        req_fail.execute.side_effect = OSError("[WinError 10054] Connection reset")
        req_ok = MagicMock()
        req_ok.execute.return_value = {"files": [{"id": "d1", "name": "FolderA"}]}

        mock_service.files.return_value.list.side_effect = [req_fail, req_ok]
        folders = drive_manager.list_folders(mock_service, "root")
        self.assertEqual(folders, [{"id": "d1", "name": "FolderA"}])

    def test_is_descendant_handles_cyclic_parents_without_recursion_error(self):
        drive_manager.clear_folder_parents_cache()
        mock_service = MagicMock()

        parent_map = {
            "f1": {"parents": ["f2"]},
            "f2": {"parents": ["f1"]},
            "child_ok": {"parents": ["mid_ok"]},
            "mid_ok": {"parents": ["root_target"]},
        }

        def fake_get(fileId="", fields=""):
            req = MagicMock()
            req.execute.return_value = parent_map.get(fileId, {"parents": []})
            return req

        mock_service.files.return_value.get.side_effect = fake_get

        self.assertFalse(drive_manager._is_descendant(mock_service, "f1", "root_target"))
        self.assertTrue(drive_manager._is_descendant(mock_service, "child_ok", "root_target"))
        drive_manager.clear_folder_parents_cache()

    def test_search_files_global_and_list_files_escape_backslash_quote_and_combine_queries(self):
        mock_service = MagicMock()
        captured_queries = []

        def fake_list(**kwargs):
            captured_queries.append(kwargs.get("q", ""))
            req = MagicMock()
            req.execute.return_value = {"files": []}
            return req

        mock_service.files.return_value.list.side_effect = fake_list

        drive_manager.search_files_global(
            mock_service,
            "root",
            name_query=r"O'Brien\Batch",
            bfo_query="BFO'01",
        )
        self.assertEqual(len(captured_queries), 1)
        q_search = captured_queries[0]
        self.assertIn(r"name contains 'O\'Brien\\Batch'", q_search)
        self.assertIn(r"name contains 'BFO\'01'", q_search)

        drive_manager.list_files(mock_service, "folder1", name_query=r"a\b'c")
        self.assertEqual(len(captured_queries), 2)
        self.assertIn(r"name contains 'a\\b\'c'", captured_queries[1])


if __name__ == "__main__":
    unittest.main()

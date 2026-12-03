import contextlib
import importlib.util
import io
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import MagicMock, patch

SCRIPT = Path(__file__).resolve().parents[1] / "notebooks" / "dam-break" / "list_hydroshare_files.py"
NEEDS_HSCLIENT_S3 = unittest.skipUnless(
    find_spec("hsclient") and find_spec("s3fs"),
    "run with: pixi run -e notebooks python -m unittest tests.test_list_hydroshare_files",
)

RESOURCE_ID = "1edaa4d7b8e54fddb8e2ae4601dc78a9"
CONTENTS = f"hydroshare-test-bucket/{RESOURCE_ID}/data/contents"
STORED = [  # what S3 returns: full keys, in no particular order
    f"{CONTENTS}/parquet/hucs/18020159/reaches.parquet",
    f"{CONTENTS}/dataset.json",
    f"{CONTENTS}/parquet/dataset-info.txt",
    f"{CONTENTS}/parquet/hucs/18020159/huc.parquet",
    f"{CONTENTS}/parquet/hucs/03020201/reaches.parquet",
]


def load_script():
    spec = importlib.util.spec_from_file_location("list_hydroshare_files", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def call(module, name, *args, **kwargs):
    """Calls one of the script's underscore-prefixed helpers (a plain attribute lookup avoids class-body name mangling)."""
    return getattr(module, name)(*args, **kwargs)


class FakeS3:
    """Stands in for the s3fs.S3FileSystem that hsclient builds, with a fixed set of keys and S3's folder behaviour."""

    def __init__(self, keys=STORED):
        self.keys = keys
        self.find_calls = []
        self.ls_calls = []

    def _folders(self, path):
        """Every folder (key prefix) below path that holds at least one key."""
        folders = set()
        for key in self.keys:
            parts = key[len(path.rstrip("/")) + 1:].split("/")[:-1]
            folders.update(path.rstrip("/") + "/" + "/".join(parts[:i + 1]) for i in range(len(parts)))
        return folders

    def find(self, path, withdirs=False):
        """Recursive listing: all files below path, plus every folder when withdirs is true."""
        self.find_calls.append((path, withdirs))
        below = [key for key in self.keys if key.startswith(path.rstrip("/") + "/")]
        # S3 promises no order, so hand them back reversed: sorting has to be the script's job.
        return sorted(below + (list(self._folders(path)) if withdirs else []), reverse=True)

    def ls(self, path, detail=False):
        """Flat listing of the direct children of path, as s3fs returns it."""
        self.ls_calls.append(path)
        prefix = path.rstrip("/") + "/"
        children = {key for key in self.keys if key.startswith(prefix) and "/" not in key[len(prefix):]}
        folders = {folder for folder in self._folders(path) if "/" not in folder[len(prefix):]}
        entries = [{"name": name, "type": "file"} for name in children] + [{"name": name, "type": "directory"} for name in folders]
        return entries if detail else [entry["name"] for entry in entries]


def hsclient_resource(s3_client):
    """Builds a real hsclient Resource whose S3 client and bucket path are fixed, so its own listing code runs."""
    from hsclient.hydroshare import Resource

    resource = Resource.__new__(Resource)
    resource._s3_client = None
    resource._s3_client_provider = lambda: s3_client
    resource._parsed_s3_bucket_path = CONTENTS
    return resource


class FakeS3Tests(unittest.TestCase):
    """The fake must behave like S3, or the listing tests prove nothing."""

    def test_find_includes_folders_only_when_asked(self):
        s3 = FakeS3()
        self.assertNotIn(f"{CONTENTS}/parquet", s3.find(CONTENTS))
        self.assertIn(f"{CONTENTS}/parquet", s3.find(CONTENTS, withdirs=True))
        self.assertIn(f"{CONTENTS}/parquet/hucs/18020159", s3.find(CONTENTS, withdirs=True))

    def test_a_flat_listing_has_only_direct_children(self):
        names = {entry["name"] for entry in FakeS3().ls(CONTENTS, detail=True)}
        self.assertEqual(names, {f"{CONTENTS}/dataset.json", f"{CONTENTS}/parquet"})


class ArgumentTests(unittest.TestCase):
    def setUp(self):
        self.script = load_script()

    def test_defaults_to_the_shared_streaming_dataset_and_the_whole_resource(self):
        arguments = call(self.script, "__parse_arguments", [])
        self.assertEqual(arguments.resource_id, RESOURCE_ID)
        self.assertEqual(arguments.folder, "")
        self.assertIsNone(arguments.username)

    def test_output_defaults_to_files_txt_next_to_the_script(self):
        arguments = call(self.script, "__parse_arguments", [])
        self.assertEqual(Path(arguments.output), SCRIPT.with_name("files.txt"))
        self.assertEqual(call(self.script, "__parse_arguments", ["--output", "-"]).output, "-")

    def test_resource_folder_and_username_can_be_given(self):
        arguments = call(self.script, "__parse_arguments", ["abc123", "--folder", "parquet/hucs", "--username", "tony"])
        self.assertEqual((arguments.resource_id, arguments.folder, arguments.username), ("abc123", "parquet/hucs", "tony"))

    def test_there_is_no_password_option_so_it_cannot_end_up_in_shell_history(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            call(self.script, "__parse_arguments", ["--password", "secret"])

    def test_help_points_to_the_hsclient_instructions(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit):
            call(self.script, "__parse_arguments", ["--help"])
        self.assertIn("github.com/hydroshare/hsclient/blob/master/docs/api/s3.md", output.getvalue())
        self.assertIn("HYDROSHARE_PASSWORD", output.getvalue())

    def test_module_docstring_keeps_the_hsclient_links(self):
        self.assertIn("https://github.com/hydroshare/hsclient/blob/master/docs/api/s3.md", self.script.__doc__)
        self.assertIn("hydroshare-s3-data-access.ipynb", self.script.__doc__)
        self.assertIn("1.2.0b2", self.script.__doc__)


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.script = load_script()

    def test_environment_variables_are_used_without_prompting(self):
        environ = {"HYDROSHARE_USERNAME": "tony", "HYDROSHARE_PASSWORD": "pw"}
        with patch("getpass.getpass") as getpass, patch("builtins.input") as prompt:
            self.assertEqual(call(self.script, "__credentials", None, environ, False), ("tony", "pw"))
        getpass.assert_not_called()
        prompt.assert_not_called()

    def test_the_username_option_overrides_the_environment(self):
        environ = {"HYDROSHARE_USERNAME": "env-user", "HYDROSHARE_PASSWORD": "pw"}
        self.assertEqual(call(self.script, "__credentials", "cli-user", environ, False), ("cli-user", "pw"))

    def test_missing_values_are_prompted_for_in_a_terminal_with_the_password_hidden(self):
        with patch("builtins.input", return_value="  tony  "), patch("getpass.getpass", return_value="pw") as getpass, \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(call(self.script, "__credentials", None, {}, True), ("tony", "pw"))
        getpass.assert_called_once()

    def test_only_the_password_is_prompted_for_when_the_username_is_known(self):
        with patch("builtins.input") as prompt, patch("getpass.getpass", return_value="pw"):
            self.assertEqual(call(self.script, "__credentials", "tony", {}, True), ("tony", "pw"))
        prompt.assert_not_called()

    def test_without_a_terminal_missing_credentials_are_an_explicit_error(self):
        with patch("getpass.getpass") as getpass:
            with self.assertRaisesRegex(RuntimeError, "No HydroShare credentials.*HYDROSHARE_USERNAME"):
                call(self.script, "__credentials", None, {"HYDROSHARE_USERNAME": "tony"}, False)
        getpass.assert_not_called()

    def test_an_empty_prompted_password_is_rejected(self):
        with patch("builtins.input", return_value="tony"), patch("getpass.getpass", return_value=""), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "both required"):
                call(self.script, "__credentials", None, {}, True)

    def test_the_password_is_never_written_to_the_output(self):
        output, errors = io.StringIO(), io.StringIO()
        with patch("getpass.getpass", return_value="hunter2"), patch("builtins.input", return_value="tony"), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            call(self.script, "__credentials", None, {}, True)
        self.assertNotIn("hunter2", output.getvalue() + errors.getvalue())


class HsclientTests(unittest.TestCase):
    def setUp(self):
        self.script = load_script()

    def test_old_hsclient_without_s3_support_is_reported_with_the_fix(self):
        class OldHydroShare:
            pass

        with patch.dict("sys.modules", {"hsclient": MagicMock(HydroShare=OldHydroShare)}):
            with self.assertRaisesRegex(RuntimeError, r"no S3 support.*1\.2\.0b2.*pixi run -e notebooks"):
                call(self.script, "__hsclient_with_s3")

    def test_an_hsclient_with_s3_support_is_returned(self):
        class NewHydroShare:
            s3_client = None

        with patch.dict("sys.modules", {"hsclient": MagicMock(HydroShare=NewHydroShare)}):
            self.assertIs(call(self.script, "__hsclient_with_s3"), NewHydroShare)


class ConnectTests(unittest.TestCase):
    def setUp(self):
        self.script = load_script()

    def test_a_rejected_login_is_a_readable_error_that_hides_the_server_response(self):
        error = Exception('Failed GET https://www.hydroshare.org:443///hsapi/userInfo/, status_code 403, '
                          'message b\'{"detail":"Invalid username/password."}\'')
        with self.assertRaises(RuntimeError) as raised:
            call(self.script, "__connect", MagicMock(side_effect=error), "tony", "pw")
        self.assertEqual(str(raised.exception), "HydroShare rejected the username or password.")

    def test_other_sign_in_failures_keep_their_message(self):
        with self.assertRaisesRegex(RuntimeError, "Could not sign in to HydroShare: no route to host"):
            call(self.script, "__connect", MagicMock(side_effect=ConnectionError("no route to host")), "tony", "pw")

    def test_the_credentials_are_passed_by_keyword_to_hsclient(self):
        hydroshare_class = MagicMock()
        self.assertIs(call(self.script, "__connect", hydroshare_class, "tony", "pw"), hydroshare_class.return_value)
        hydroshare_class.assert_called_once_with(username="tony", password="pw")


@NEEDS_HSCLIENT_S3
class ListingTests(unittest.TestCase):
    def setUp(self):
        self.script = load_script()
        self.s3 = FakeS3()
        self.hydroshare = MagicMock()
        self.hydroshare.s3_client = self.s3
        self.hydroshare.resource.side_effect = lambda resource_id, validate=True: hsclient_resource(self.s3)

    def test_lists_paths_relative_to_the_contents_folder_in_sorted_order(self):
        files = call(self.script, "__list_files", self.hydroshare, RESOURCE_ID, "")
        self.assertEqual(files, [
            "dataset.json",
            "parquet/dataset-info.txt",
            "parquet/hucs/03020201/reaches.parquet",
            "parquet/hucs/18020159/huc.parquet",
            "parquet/hucs/18020159/reaches.parquet",
        ])
        self.assertEqual(self.s3.find(CONTENTS), sorted(self.s3.find(CONTENTS), reverse=True), "the fake must return unsorted data")
        self.assertEqual(self.s3.find_calls[0], (CONTENTS, False))  # recursive, and no folder entries
        self.s3.find_calls.clear()
        call(self.script, "__list_files", self.hydroshare, RESOURCE_ID, "")
        self.assertEqual(self.s3.find_calls, [(CONTENTS, False)])
        self.assertEqual(self.s3.ls_calls, [])
        self.assertTrue(any("/" in name for name in files), "files in subfolders must be listed, not only the top level")
        self.assertFalse(any(name.endswith("/") or name in ("parquet", "parquet/hucs") for name in files), "no folder entries")

    def test_a_folder_limits_the_listing_to_that_folder(self):
        files = call(self.script, "__list_files", self.hydroshare, RESOURCE_ID, "parquet/hucs/18020159")
        self.assertEqual(files, ["parquet/hucs/18020159/huc.parquet", "parquet/hucs/18020159/reaches.parquet"])
        self.assertEqual(self.s3.find_calls, [(f"{CONTENTS}/parquet/hucs/18020159", False)])

    def test_the_resource_is_opened_without_loading_its_metadata(self):
        call(self.script, "__list_files", self.hydroshare, RESOURCE_ID, "")
        self.hydroshare.resource.assert_called_once_with(RESOURCE_ID, validate=False)

    def test_an_empty_resource_lists_nothing(self):
        self.s3.keys = []
        self.assertEqual(call(self.script, "__list_files", self.hydroshare, RESOURCE_ID, ""), [])

    def test_no_s3_credentials_is_an_explicit_error_and_nothing_is_listed(self):
        self.hydroshare.s3_client = None
        with self.assertRaisesRegex(RuntimeError, "did not provide S3 credentials"):
            call(self.script, "__list_files", self.hydroshare, RESOURCE_ID, "")
        self.hydroshare.resource.assert_not_called()

    def test_listing_failures_name_the_resource(self):
        self.s3.find = MagicMock(side_effect=PermissionError("Access Denied"))
        with self.assertRaisesRegex(RuntimeError, f"Could not list resource {RESOURCE_ID}: Access Denied"):
            call(self.script, "__list_files", self.hydroshare, RESOURCE_ID, "")


class MainTests(unittest.TestCase):
    def setUp(self):
        self.script = load_script()
        self.hydroshare = MagicMock()

    def run_main(self, argv, files=("b.txt", "a.txt"), connect_error=None, hsclient_error=None):
        output, errors = io.StringIO(), io.StringIO()
        credentials = ("tony", "pw")
        connect = MagicMock(side_effect=connect_error, return_value=self.hydroshare)
        list_files = MagicMock(return_value=sorted(files))
        self.hydroshare_class = MagicMock(name="HydroShare")
        patches = {"__hsclient_with_s3": MagicMock(side_effect=hsclient_error, return_value=self.hydroshare_class),
                   "__credentials": MagicMock(return_value=credentials), "__connect": connect, "__list_files": list_files}
        with contextlib.ExitStack() as stack:
            for name, mock in patches.items():
                stack.enter_context(patch.object(self.script, name, mock))
            stack.enter_context(contextlib.redirect_stdout(output))
            stack.enter_context(contextlib.redirect_stderr(errors))
            status = self.script.main(argv)
        return status, output.getvalue(), errors.getvalue(), patches

    def test_saves_one_path_per_line_next_to_the_script_by_default(self):
        written = {}
        with patch.object(Path, "write_text", autospec=True, side_effect=lambda path, text: written.update({path: text})):
            status, output, errors, patches = self.run_main([])
        self.assertEqual(status, 0)
        self.assertEqual(written, {SCRIPT.with_name("files.txt"): "a.txt\nb.txt\n"})
        self.assertEqual(output, "")
        self.assertEqual(errors, f"2 files in resource {RESOURCE_ID}, saved to {SCRIPT.with_name('files.txt')}\n")
        patches["__connect"].assert_called_once_with(self.hydroshare_class, "tony", "pw")
        patches["__list_files"].assert_called_once_with(self.hydroshare, RESOURCE_ID, "")

    def test_output_saves_to_the_given_file(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "listing.txt"
            status, output, errors, _ = self.run_main(["--output", str(target)])
            self.assertEqual(target.read_text(), "a.txt\nb.txt\n")
        self.assertEqual((status, output), (0, ""))
        self.assertIn(f"saved to {target}", errors)

    def test_output_dash_prints_to_stdout_and_the_count_goes_to_stderr(self):
        status, output, errors, _ = self.run_main(["--output", "-"])
        self.assertEqual(status, 0)
        self.assertEqual(output, "a.txt\nb.txt\n")
        self.assertEqual(errors, f"2 files in resource {RESOURCE_ID}\n")

    def test_the_folder_and_resource_arguments_reach_the_listing(self):
        status, output, errors, patches = self.run_main(["abc", "--folder", "parquet", "--output", "-"], files=["parquet/x"])
        self.assertEqual(status, 0)
        patches["__list_files"].assert_called_once_with(self.hydroshare, "abc", "parquet")
        self.assertEqual(errors, "1 files under parquet in resource abc\n")

    def test_an_empty_listing_writes_an_empty_file(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "listing.txt"
            status, output, errors, _ = self.run_main(["--output", str(target)], files=[])
            self.assertEqual(target.read_text(), "")
        self.assertEqual((status, output), (0, ""))
        self.assertIn("0 files", errors)

    def test_an_unwritable_output_is_an_error_naming_the_file(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "missing" / "listing.txt"
            status, output, errors, _ = self.run_main(["--output", str(target)])
        self.assertEqual((status, output), (1, ""))
        self.assertIn(f"error: Could not write {target}", errors)

    def test_errors_exit_with_status_1_and_do_not_touch_the_output_file(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "listing.txt"
            target.write_text("previous\n")
            status, output, errors, patches = self.run_main(
                ["--output", str(target)], connect_error=RuntimeError("HydroShare rejected the username or password."))
            self.assertEqual(target.read_text(), "previous\n")
        self.assertEqual(status, 1)
        self.assertEqual(output, "")
        self.assertEqual(errors, "error: HydroShare rejected the username or password.\n")
        patches["__list_files"].assert_not_called()

    def test_an_hsclient_without_s3_stops_before_any_credentials_are_requested(self):
        status, output, errors, patches = self.run_main(["--output", "-"], hsclient_error=RuntimeError("This hsclient has no S3 support"))
        self.assertEqual((status, output), (1, ""))
        self.assertIn("no S3 support", errors)
        patches["__credentials"].assert_not_called()
        patches["__connect"].assert_not_called()

    def test_unexpected_exceptions_are_not_swallowed(self):
        with self.assertRaises(ZeroDivisionError):
            self.run_main(["--output", "-"], connect_error=ZeroDivisionError())


if __name__ == "__main__":
    unittest.main()

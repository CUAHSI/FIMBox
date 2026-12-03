"""
List the files stored in a HydroShare resource, over S3.

HydroShare resources can hold thousands of files, and its web page and REST file
listing are slow for those. This script lists them through HydroShare's S3
interface using hsclient, and saves one path per line (relative to the
resource's contents folder) to files.txt next to this script. Progress and
errors go to standard error. Use --output to save somewhere else, or
--output - to print the listing on standard output so it can be piped:

    pixi run -e notebooks python notebooks/dam-break/list_hydroshare_files.py

Listing needs a HydroShare username and password. hsclient exchanges them for
temporary S3 credentials, which is why HydroShare OAuth tokens, including the
FIMBox session token, do not work here. The script prompts for them, or reads
HYDROSHARE_USERNAME and HYDROSHARE_PASSWORD from the environment. There is
deliberately no password option, because command lines end up in shell history.

S3 support is only in hsclient 1.2.0b2 and newer (the 1.1.9 release has none), and
the `notebooks` Pixi environment pins a new enough version.

Instructions from the hsclient project:

  - S3 access: https://github.com/hydroshare/hsclient/blob/master/docs/api/s3.md
  - Example notebook: https://github.com/hydroshare/hsclient/blob/master/docs/examples/hydroshare-s3-data-access.ipynb

In short, those instructions are:

    from hsclient import HydroShare

    hs = HydroShare()
    hs.sign_in()                                    # prompts for username and password
    resource = hs.resource("<resource_id>")
    resource.s3_list_objects(recursive=True, include_folders=False)
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

DEFAULT_OUTPUT = Path(__file__).resolve().with_name("files.txt")
DEFAULT_RESOURCE_ID = "1edaa4d7b8e54fddb8e2ae4601dc78a9"  # the shared streaming HAND-FIM dataset
USERNAME_VARIABLE = "HYDROSHARE_USERNAME"
PASSWORD_VARIABLE = "HYDROSHARE_PASSWORD"


def __parse_arguments(argv):
    """
    Parses the command line.

    Arguments:
        argv - list[str] | None: The arguments after the program name, or None for sys.argv.
    Returns:
        argparse.Namespace: The parsed arguments.
    """

    parser = argparse.ArgumentParser(
        description="List the files in a HydroShare resource over S3, saving one path per line.",
        epilog=(
            f"Credentials come from the {USERNAME_VARIABLE} and {PASSWORD_VARIABLE} environment "
            "variables, or are prompted for. hsclient S3 documentation: "
            "https://github.com/hydroshare/hsclient/blob/master/docs/api/s3.md"
        ),
    )
    parser.add_argument(
        "resource_id", nargs="?", default=DEFAULT_RESOURCE_ID,
        help="The HydroShare resource ID (default: %(default)s).",
    )
    parser.add_argument(
        "--folder", default="",
        help="Only list this folder of the resource, relative to its contents folder, "
             "for example parquet/hucs/18020159.",
    )
    parser.add_argument(
        "--output", default=str(DEFAULT_OUTPUT),
        help="The file to save the listing to, or - for standard output (default: %(default)s).",
    )
    parser.add_argument(
        "--username", default=None,
        help=f"The HydroShare username (default: ${USERNAME_VARIABLE}, otherwise prompted for).",
    )
    return parser.parse_args(argv)


def __credentials(username, environ, interactive):
    """
    Finds the HydroShare username and password, prompting for what is missing.

    Arguments:
        username - str | None: The username from the command line.
        environ - Mapping[str, str]: The environment variables.
        interactive - bool: Whether standard input is a terminal that can be prompted.
    Returns:
        tuple[str, str]: The username and password.
    """

    username = username or environ.get(USERNAME_VARIABLE, "")
    password = environ.get(PASSWORD_VARIABLE, "")
    if (not username or not password) and not interactive:
        raise RuntimeError(
            f"No HydroShare credentials. Set {USERNAME_VARIABLE} and {PASSWORD_VARIABLE}, "
            "or run the script from a terminal to be prompted."
        )
    if not username:
        sys.stderr.write("HydroShare username: ")
        sys.stderr.flush()
        username = input().strip()
    if not password:
        password = getpass.getpass(f"Password for {username}: ")
    if not username or not password:
        raise RuntimeError("A HydroShare username and password are both required.")
    return username, password


def __hsclient_with_s3():
    """
    Imports hsclient's HydroShare class, checking that this hsclient can use S3.

    Returns:
        type: The hsclient.HydroShare class.
    """

    from hsclient import HydroShare

    if not hasattr(HydroShare, "s3_client"):
        raise RuntimeError(
            "This hsclient has no S3 support (it needs 1.2.0b2 or newer). Run the script with "
            "the notebooks environment: pixi run -e notebooks python notebooks/dam-break/list_hydroshare_files.py"
        )
    return HydroShare


def __connect(hydroshare_class, username, password):
    """
    Signs in to HydroShare with hsclient.

    Arguments:
        hydroshare_class - type: The hsclient.HydroShare class.
        username - str: The HydroShare username.
        password - str: The HydroShare password.
    Returns:
        hsclient.HydroShare: The signed-in client.
    """

    try:
        return hydroshare_class(username=username, password=password)
    except Exception as error:
        if "Invalid username/password" in str(error):
            raise RuntimeError("HydroShare rejected the username or password.") from None
        raise RuntimeError(f"Could not sign in to HydroShare: {error}") from error


def __list_files(hydroshare, resource_id, folder):
    """
    Lists a resource's files over S3.

    Arguments:
        hydroshare - hsclient.HydroShare: The signed-in client.
        resource_id - str: The HydroShare resource ID.
        folder - str: The folder to list, relative to the resource's contents folder, or empty for all of it.
    Returns:
        list[str]: The file paths relative to the contents folder, in sorted order.
    """

    if hydroshare.s3_client is None:  # the first access requests S3 credentials from HydroShare
        raise RuntimeError(
            "HydroShare did not provide S3 credentials for this account (see the warning above). "
            "S3 access needs a username and password sign-in."
        )
    try:
        resource = hydroshare.resource(resource_id, validate=False)
        files = resource.s3_list_objects(folder_path=folder or None, recursive=True, include_folders=False)
    except Exception as error:
        raise RuntimeError(f"Could not list resource {resource_id}: {error}") from error
    return sorted(files)


def __write_listing(files, output):
    """
    Writes the file paths, one per line.

    Arguments:
        files - list[str]: The file paths.
        output - str: The file to write, or - for standard output.
    """

    text = "".join(f"{path}\n" for path in files)
    if output == "-":
        sys.stdout.write(text)
        return
    try:
        Path(output).write_text(text)
    except OSError as error:
        raise RuntimeError(f"Could not write {output}: {error}") from error


def main(argv=None):
    """
    Lists the files of a HydroShare resource and saves the listing.

    Arguments:
        argv - list[str] | None: The arguments after the program name, or None for sys.argv.
    Returns:
        int: The exit status, 0 on success and 1 on an error.
    """

    arguments = __parse_arguments(argv)
    try:
        hydroshare_class = __hsclient_with_s3()  # before prompting, so nobody types a password for nothing
        username, password = __credentials(arguments.username, os.environ, sys.stdin.isatty())
        hydroshare = __connect(hydroshare_class, username, password)
        files = __list_files(hydroshare, arguments.resource_id, arguments.folder)
        __write_listing(files, arguments.output)
    except RuntimeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    where = f" under {arguments.folder}" if arguments.folder else ""
    saved = "" if arguments.output == "-" else f", saved to {arguments.output}"
    print(f"{len(files)} files{where} in resource {arguments.resource_id}{saved}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

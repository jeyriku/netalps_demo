"""Publish missing distribution files; never replace an existing release."""

import os
from pathlib import Path
import subprocess
import sys
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit
from urllib.request import urlopen


class IndexLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.filenames = set()

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.filenames.add(Path(unquote(urlsplit(href).path)).name)


def main():
    artifacts = sorted(Path("dist").glob("*.whl")) + sorted(Path("dist").glob("*.tar.gz"))
    if not artifacts:
        raise SystemExit("No distribution files found in dist/")
    index = IndexLinks()
    try:
        with urlopen(os.environ["NEXUS_SIMPLE_URL"], timeout=30) as response:
            index.feed(response.read().decode("utf-8"))
    except HTTPError as error:
        if error.code != 404:
            raise
    pending = [str(path) for path in artifacts if path.name not in index.filenames]
    if not pending:
        print("All distribution filenames already exist in Nexus; bump the version for changes.")
        return
    subprocess.run(
        [sys.executable, "-m", "twine", "upload", "--non-interactive",
         "--repository", "nexus", *pending],
        check=True,
    )


if __name__ == "__main__":
    main()

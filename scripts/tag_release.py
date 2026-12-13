"""Create the release tag on GitLab or verify the tag for a retried job."""

import json
import os
import sys
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


def main():
    version = sys.argv[1]
    commit = os.environ["CI_COMMIT_SHA"]
    project = os.environ["CI_PROJECT_ID"]
    tags_url = f'{os.environ["CI_API_V4_URL"]}/projects/{project}/repository/tags'
    headers = {"PRIVATE-TOKEN": os.environ["GITLAB_API_TOKEN"]}

    try:
        request = Request(f"{tags_url}/{quote(version, safe='')}", headers=headers)
        with urlopen(request, timeout=30) as response:
            tag = json.load(response)
    except HTTPError as error:
        if error.code != 404:
            raise
        data = urlencode({"tag_name": version, "ref": commit, "message": f"NetAlps Demo {version}"})
        request = Request(tags_url, data=data.encode(), headers=headers)
        with urlopen(request, timeout=30) as response:
            tag = json.load(response)

    if tag["commit"]["id"] != commit:
        raise SystemExit(f"Tag {version} already belongs to a different commit. Bump the version.")
    print(f"GitLab tag {version} points to {commit}.")


if __name__ == "__main__":
    main()

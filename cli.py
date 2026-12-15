#!/usr/bin/env python3
"""Install or remove the NetAlps demo on a local Linux Docker host."""

import argparse
import base64
import fcntl
import json
import os
import platform
import secrets
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4

__version__ = "0.1.2"
SOURCE = Path(__file__).resolve().parent
ROOT = SOURCE if not __package__ else (
    Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "netalps_demo"
).resolve()
STATE = ROOT / ".netalps"
ENV_FILE = ROOT / ".env"
UPSTREAM = STATE / "infrahub.yaml"
LAB_MARKER = STATE / "linux-link.started"
LAB = ROOT / "labs" / "linux-link"
TOPOLOGY = LAB / "linux-link.clab.yml"
NODES = ["clab-netalps-linux-link-left", "clab-netalps-linux-link-right"]
PYATS_IMAGE = "netalps-demo-pyats:local"
INFRAHUB_URL = "https://raw.githubusercontent.com/opsmill/infrahub/stable/docker-compose.yml"
SUDO = [] if os.geteuid() == 0 else ["sudo"]
DOCKER = ["docker", "--host", "unix:///var/run/docker.sock"]
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def run(command, *, capture=False, check=True, data=None, env=None):
    return subprocess.run(
        command, cwd=ROOT, text=True, input=data, env=env, check=check,
        capture_output=capture,
    )


def works(command):
    try:
        return run(command, capture=True, check=False).returncode == 0
    except FileNotFoundError:
        return False


def download(url):
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def prepare_env():
    template = (ROOT / ".env.example").read_text()
    if not ENV_FILE.exists():
        fd = os.open(ENV_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as file:
            file.write(template)
    ENV_FILE.chmod(0o600)

    existing = env_keys()
    defaults = dict(line.split("=", 1) for line in template.splitlines()
                    if line and not line.startswith("#"))
    defaults.update({
        "INFRAHUB_DB_USERNAME": "neo4j",
        "INFRAHUB_DB_PASSWORD": secrets.token_hex(24),
        "INFRAHUB_BROKER_USERNAME": "infrahub",
        "INFRAHUB_BROKER_PASSWORD": secrets.token_hex(24),
        "INFRAHUB_TASKMANAGER_DB_USER": "postgres",
        "INFRAHUB_TASKMANAGER_DB_PASSWORD": secrets.token_hex(24),
        "INFRAHUB_INITIAL_ADMIN_TOKEN": str(uuid4()),
        "INFRAHUB_INITIAL_AGENT_TOKEN": str(uuid4()),
        "INFRAHUB_SECURITY_SECRET_KEY": secrets.token_hex(32),
        "WEB_CONCURRENCY": "2",
    })
    missing = {key: value for key, value in defaults.items() if key not in existing}
    if missing:
        with ENV_FILE.open("a") as file:
            file.write("\n" + "".join(f"{key}={value}\n" for key, value in missing.items()))


def env_keys():
    if not ENV_FILE.exists():
        return set()
    return {line.split("=", 1)[0].strip().removeprefix("export ")
            for line in ENV_FILE.read_text().splitlines()
            if "=" in line and not line.lstrip().startswith("#")}


def docker_install():
    release = dict(line.split("=", 1) for line in Path("/etc/os-release").read_text().splitlines()
                   if "=" in line and not line.startswith("#"))
    distro = release.get("ID", "").strip('"')
    suite = release.get("UBUNTU_CODENAME", release.get("VERSION_CODENAME", "")).strip('"')
    if distro not in {"ubuntu", "debian"} or not suite:
        raise RuntimeError("Automatic Docker installation requires Ubuntu or Debian.")

    repo = f"https://download.docker.com/linux/{distro}"
    keyring = Path("/etc/apt/keyrings/docker.asc")
    source = Path("/etc/apt/sources.list.d/docker.sources")
    if not source.exists() and not source.with_suffix(".list").exists():
        key = download(repo + "/gpg").decode()
        arch = run(["dpkg", "--print-architecture"], capture=True).stdout.strip()
        run([*SUDO, "install", "-d", "-m", "0755", str(keyring.parent)])
        if not keyring.exists():
            run([*SUDO, "tee", str(keyring)], capture=True, data=key)
            run([*SUDO, "chmod", "0644", str(keyring)])
        entry = (f"Types: deb\nURIs: {repo}\nSuites: {suite}\nComponents: stable\n"
                 f"Architectures: {arch}\nSigned-By: {keyring}\n")
        run([*SUDO, "tee", str(source)], capture=True, data=entry)
    run([*SUDO, "apt-get", "update"])
    packages = ["docker-compose-plugin", "docker-buildx-plugin"]
    if not works(["docker", "--version"]):
        packages += ["docker-ce", "docker-ce-cli", "containerd.io"]
    run([*SUDO, "apt-get", "install", "-y", *packages])


def prepare_docker(install=False):
    if install and not works([*DOCKER, "compose", "version"]):
        docker_install()
    if install and not (works([*DOCKER, "info"]) or works(["sudo", "-n", *DOCKER, "info"])):
        run([*SUDO, "systemctl", "start", "docker"])
    if not works([*DOCKER, "info"]):
        run([*SUDO, *DOCKER, "info"], capture=True)
        DOCKER[:0] = SUDO


def compose(*args, infrahub=False, **kwargs):
    if infrahub:
        project = ["-p", "netalps-demo-infrahub", "-f", str(UPSTREAM),
                   "-f", str(ROOT / "infrahub.override.yaml")]
    else:
        project = ["-p", "netalps-demo", "-f", str(ROOT / "compose.yaml")]
    cmd = [*DOCKER, "compose", "--project-directory", str(ROOT), *project]
    if ENV_FILE.exists():
        cmd.extend(["--env-file", str(ENV_FILE)])
    keys = env_keys()
    env = {key: value for key, value in os.environ.items()
           if key not in keys and not key.startswith(("COMPOSE_", "INFRAHUB_"))}
    return run([*cmd, *args], env=env, **kwargs)


def containerlab(image, *args):
    docker_root = run([*DOCKER, "info", "--format", "{{.DockerRootDir}}"],
                      capture=True).stdout.strip()
    command = [*DOCKER, "run", "--rm", "--privileged", "--network", "host", "--pid", "host",
               "-v", "/var/run/docker.sock:/var/run/docker.sock",
               "-v", "/var/run/netns:/var/run/netns", "-v", "/etc/hosts:/etc/hosts",
               "-v", f"{docker_root}/containers:/var/lib/docker/containers",
               "-v", f"{LAB}:{LAB}", "-w", str(LAB), "--entrypoint", "containerlab", image]
    run([*command, *args, "-t", str(TOPOLOGY)])


def node_state(node):
    result = run([*DOCKER, "container", "inspect", "--format", "{{.State.Running}}", node],
                 capture=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def deploy_lab(image):
    states = [node_state(node) for node in NODES]
    if any(states) and not LAB_MARKER.exists():
        raise RuntimeError("The starter lab container names already exist on this Docker host.")
    if all(state == "true" for state in states):
        return
    if LAB_MARKER.exists():
        containerlab(LAB_MARKER.read_text().strip(), "destroy", "--cleanup")
    LAB_MARKER.write_text(image + "\n")
    containerlab(image, "deploy")


def request(url, *, password=None, method="GET", body=None):
    headers = {}
    if password is not None:
        token = base64.b64encode(f"admin:{password}".encode()).decode()
        headers["Authorization"] = f"Basic {token}"
    if body is not None:
        headers["Content-Type"] = "text/plain"
    with HTTP.open(urllib.request.Request(url, data=body, headers=headers, method=method),
                   timeout=5) as response:
        return response.status


def configure_nexus(base, password):
    users = base + "/service/rest/v1/security/users?userId=admin"
    try:
        request(users, password=password)
        return
    except urllib.error.HTTPError as error:
        if error.code not in {401, 403}:
            raise

    initial = compose("exec", "-T", "nexus", "cat", "/nexus-data/admin.password",
                      capture=True, check=False)
    if initial.returncode or not initial.stdout.strip():
        raise RuntimeError("Nexus rejected NEXUS_ADMIN_PASSWORD and its bootstrap password is unavailable.")
    request(base + "/service/rest/v1/security/users/admin/change-password",
            password=initial.stdout.strip(), method="PUT", body=password.encode())
    request(users, password=password)


def progress(done, total, message):
    filled = 24 * done // total
    bar = "#" * filled + "-" * (24 - filled)
    print(f"[{bar}] {done}/{total} {message}", flush=True)


def ready(services, timeout):
    pending = dict(services)
    deadline = time.monotonic() + timeout
    while pending and time.monotonic() < deadline:
        for name, url in list(pending.items()):
            try:
                request(url)
            except (OSError, urllib.error.URLError):
                continue
            del pending[name]
            progress(len(services) - len(pending), len(services), f"{name} is ready")
        if pending:
            time.sleep(3)
    if pending:
        raise RuntimeError("Startup timed out waiting for " + ", ".join(pending) +
                           ". Check both Compose projects with docker ps -a and docker logs.")


def settings():
    output = compose("config", "--environment", capture=True).stdout
    return dict(line.split("=", 1) for line in output.splitlines() if "=" in line)


def prepare_assets():
    if ROOT == SOURCE:
        return
    paths = [".env.example", "compose.yaml", "infrahub.override.yaml",
             "labs/linux-link/.dockerignore", "labs/linux-link/Dockerfile",
             "labs/linux-link/linux-link.clab.yml", "labs/linux-link/smoke.py"]
    for relative in paths:
        destination = ROOT / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SOURCE / relative, destination)


def install(timeout):
    progress(0, 7, "Preparing credentials and Docker")
    prepare_assets()
    prepare_env()
    certificates = run(["dpkg-query", "-W", "-f=${db:Status-Status}", "ca-certificates"],
                       capture=True, check=False)
    if certificates.stdout.strip() != "installed":
        run([*SUDO, "apt-get", "update"])
        run([*SUDO, "apt-get", "install", "-y", "ca-certificates"])
    prepare_docker(install=True)
    progress(1, 7, "Validating service configuration")
    if not UPSTREAM.exists():
        payload = download(INFRAHUB_URL)
        if b"infrahub-server:" not in payload:
            raise RuntimeError("The Infrahub download did not contain its Compose stack.")
        temporary = UPSTREAM.with_suffix(".tmp")
        temporary.write_bytes(payload)
        temporary.replace(UPSTREAM)
    compose("config", "--quiet")
    infrahub_services = json.loads(compose("config", "--format", "json", infrahub=True,
                                           capture=True).stdout)["services"]
    for service, spec in infrahub_services.items():
        for port in spec.get("ports", []):
            if port.get("host_ip") != "127.0.0.1" or service != "infrahub-server":
                raise RuntimeError(f"Unexpected published port in Infrahub service {service}.")
    config = settings()

    progress(2, 7, "Starting GitLab CE, Nexus CE, Grafana and Infrahub")
    compose("up", "-d")
    compose("up", "-d", infrahub=True)
    progress(3, 7, "Building pyATS and deploying the starter lab")
    compose("build", "pyats")
    deploy_lab(config["CONTAINERLAB_IMAGE"])

    progress(4, 7, "Waiting for web services")
    urls = {key: "http://127.0.0.1:" + config[f"{key.upper()}_PORT"]
            for key in ("GitLab", "Nexus", "Infrahub", "Grafana")}
    ready({
        "GitLab": urls["GitLab"] + "/users/sign_in",
        "Nexus": urls["Nexus"] + "/service/rest/v1/status",
        "Infrahub": urls["Infrahub"] + "/api/config",
        "Grafana": urls["Grafana"] + "/api/health",
    }, timeout)
    progress(5, 7, "Configuring Nexus administrator")
    configure_nexus(urls["Nexus"], config["NEXUS_ADMIN_PASSWORD"])
    progress(6, 7, "Running the pyATS connectivity check")
    smoke()
    progress(7, 7, "Installation complete")
    passwords = {"GitLab": "GITLAB_ROOT_PASSWORD", "Nexus": "NEXUS_ADMIN_PASSWORD",
                 "Infrahub": "INFRAHUB_INITIAL_ADMIN_PASSWORD",
                 "Grafana": "GRAFANA_ADMIN_PASSWORD"}
    print("\nWeb services (accessible on this host):")
    for name, url in urls.items():
        user = {"GitLab": "root", "Grafana": config["GRAFANA_ADMIN_USER"]}.get(name, "admin")
        print(f"  {name:<9} {url}  username: {user}  initial password: {config[passwords[name]]}")
    print("  Passwords may differ if changed in an existing service.")
    print(f"  Configuration and credentials: {ENV_FILE}")
    print("  For remote access, forward these loopback ports over SSH (see README).")
    print("\nStarter lab and pyATS:")
    for node in NODES:
        print(f"  Open {node}: sudo docker exec -it {node} sh")
    print(f"  Run the connectivity test: {shlex.quote(sys.argv[0])} --test")


def smoke():
    run([*DOCKER, "run", "--rm", "--network", f"container:{NODES[0]}",
         "--cap-add", "NET_RAW", PYATS_IMAGE, "python", "smoke.py"])


def uninstall(purge):
    if not (ENV_FILE.exists() or LAB_MARKER.exists() or UPSTREAM.exists()):
        print("No demo installation found.")
        return
    progress(0, 3, "Connecting to local Docker")
    prepare_docker()
    progress(1, 3, "Removing the starter lab")
    if LAB_MARKER.exists():
        containerlab(LAB_MARKER.read_text().strip(), "destroy", "--cleanup")
        LAB_MARKER.unlink()
    progress(2, 3, "Removing demo services")
    options = ["--volumes"] if purge else []
    if UPSTREAM.exists():
        compose("down", "--remove-orphans", *options, infrahub=True)
    if ENV_FILE.exists():
        compose("down", "--remove-orphans", *options)
    if works([*DOCKER, "image", "inspect", PYATS_IMAGE]):
        run([*DOCKER, "image", "rm", PYATS_IMAGE])
    if purge:
        UPSTREAM.unlink(missing_ok=True)
        ENV_FILE.unlink(missing_ok=True)
    progress(3, 3, "Demo removed" if purge else "Demo removed. Service data and .env retained.")


def execute():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--install", action="store_true", help="install, start and check the demo")
    action.add_argument("--uninstall", action="store_true", help="remove lab and service containers")
    action.add_argument("--test", action="store_true", help="rerun the starter lab's pyATS check")
    parser.add_argument("--purge", action="store_true",
                        help="also delete demo volumes and .env (requires --uninstall)")
    parser.add_argument("--timeout", type=int, default=900, metavar="SECONDS",
                        help="web startup timeout (default: 900)")
    args = parser.parse_args()
    if args.purge and not args.uninstall:
        parser.error("--purge requires --uninstall")
    if args.timeout < 1:
        parser.error("--timeout must be positive")
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("Use an x86-64 Linux host or VM with a local rootful Docker Engine.")
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    STATE.mkdir(mode=0o700, exist_ok=True)
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.install:
            install(args.timeout)
        elif args.uninstall:
            uninstall(args.purge)
        else:
            prepare_docker()
            smoke()


def main():
    try:
        execute()
    except BlockingIOError:
        sys.exit("Another netalps_demo command is already running.")
    except subprocess.CalledProcessError as error:
        if error.stderr:
            print(error.stderr.strip(), file=sys.stderr)
        sys.exit(f"Command failed with exit status {error.returncode}.")
    except (OSError, RuntimeError) as error:
        sys.exit(f"Error: {error}")
    except KeyboardInterrupt:
        sys.exit(130)

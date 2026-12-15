# NetAlps demo

Run the installer on an **x86-64 Ubuntu or Debian Linux host or VM** with Python 3.9+, sudo access (or root), and internet access. Allocate about **16 GB RAM, 4 CPU cores, and 40 GB free disk** as a starting point. The installer uses a local rootful Docker Engine and installs Docker Engine, Compose, and Buildx from Docker's APT repository when needed. For Compose already installed, use version 2.24.4 or newer. Containerlab and pyATS run as containers.

```sh
./netalps_demo --install
./netalps_demo --test
./netalps_demo --uninstall
```

Use `./netalps_demo --help` for all options. Add the project folder to your PATH to invoke the command as `netalps_demo` from anywhere. The install shows stage progress and checks each web endpoint, configures Nexus's initial admin password, and runs a pyATS test across the starter lab's data-plane link.

After a successful install, the terminal shows each service's configured URL, username and initial password, plus commands to enter the lab nodes and rerun the test. The displayed initial passwords may differ from the current passwords if they were changed in an existing service.

| Service | Local URL | Default username |
| --- | --- | --- |
| GitLab CE | http://localhost:8080 | `root` |
| Nexus Repository CE | http://localhost:8081 | `admin` |
| Infrahub Community | http://localhost:8000 | `admin` |
| Grafana | http://localhost:3000 | `admin` |

The initial web password is `admin123!` for all four services. The installer generates a git-ignored `.env` with mode 0600 and creates unique Infrahub database and broker passwords, API tokens, and a signing secret. To change the defaults before first boot, copy `.env.example` to `.env` and edit it. Existing databases retain their passwords when bootstrap values change. Use each application's password change flow for a running deployment, and keep the Nexus entry in sync for installer reruns.

All web ports bind to IPv4 loopback on the Linux host. From another machine, forward the ports over SSH using the same local port numbers so GitLab's generated URLs work:

```sh
ssh -N -L 8080:127.0.0.1:8080 -L 8081:127.0.0.1:8081 \
  -L 8000:127.0.0.1:8000 -L 3000:127.0.0.1:3000 user@lab-host
```

## Labs and removal

The starter topology and its test live under `labs/linux-link/`. It connects two Alpine Linux nodes directly and verifies that the left node reaches the right on `eth1`. Put additional Containerlab topologies under `labs/<name>/`. The installer deploys the starter topology automatically.

The installer caches OpsMill's upstream Infrahub Compose definition in `.netalps/` so reruns and teardown use the same definition. The other upstream image tags can be pinned in `.env` before first install. Each Linux host supports one installer-managed NetAlps demo.

`--uninstall` destroys the starter topology, removes service containers and networks, and removes the locally built pyATS image. It keeps service data and credentials for reinstall. `--uninstall --purge` also deletes the demo's service volumes, credentials, and cached Infrahub definition. Host Docker packages and shared upstream images stay installed.

Upstream references: [Docker Engine](https://docs.docker.com/engine/install/ubuntu/), [Containerlab](https://containerlab.dev/install/), [GitLab Docker configuration](https://docs.gitlab.com/install/docker/configuration/), [Nexus Repository image](https://hub.docker.com/r/sonatype/nexus3), [Infrahub Community](https://docs.infrahub.app/deploy-manage/install-configure/install/community), [Grafana](https://grafana.com/docs/grafana/latest/setup-grafana/configure-docker/), [pyATS](https://devnet-pubhub-site.s3.amazonaws.com/media/pyats/docs/getting_started/index.html).

## Python package

Install the release wheel into a Python environment with `python3 -m pip install netalps_demo-<version>-py3-none-any.whl`, then run `netalps_demo --install`. A package installation stores the demo workspace under `${XDG_DATA_HOME:-$HOME/.local/share}/netalps_demo`. A source checkout uses its project directory. Run `netalps_demo --version` to see the installed version.

Release from GitLab by updating `__version__` in `cli.py` and pushing the release commit to `main`. GitLab CI builds and tests the distribution, publishes the wheel and source archive to Nexus, tags the published commit, and mirrors it to GitHub. The pipeline uses the existing PyVault release credentials or the GitLab and GitHub token variables when configured.

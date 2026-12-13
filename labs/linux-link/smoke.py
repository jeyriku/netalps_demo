"""Check the directly connected data-plane link from the left node."""
import subprocess

from pyats import aetest


class LinuxLink(aetest.Testcase):
    @aetest.test
    def can_reach_peer(self):
        result = subprocess.run(
            ["ping", "-I", "eth1", "-c", "3", "-W", "2", "192.0.2.2"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        output = result.stdout + result.stderr
        if result.returncode:
            self.failed(output)
        self.passed(output)


if __name__ == "__main__":
    aetest.main()

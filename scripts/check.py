"""Can this machine reach what the skills need? Standard library only, so it runs where packages cannot be installed.

    python3 scripts/check.py [skill ...]

Prints one line per host and exits 1 if any is blocked. Run it first in a sandbox, or after a fetch fails to connect."""

import shutil
import sys
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlsplit

# host lists mirror HOSTS in each skill's scripts/fetch.py
NEEDS = {
    "packages": ["pypi.org", "files.pythonhosted.org"],  # uv installs the Python packages from here on first run
    "chirps-rainfall": ["dynamical-ucsb-chc-chirps.s3.us-west-2.amazonaws.com"],
    "chirts-temperature": ["huggingface.co"],
    "agera5-climate": ["arco.datastores.ecmwf.int"],
    "elevation": ["copernicus-dem-90m.s3.amazonaws.com"],
    "soilgrids-soil": ["huggingface.co"],  # 1 km, the default; 250 m reads files.isric.org
    "climate-hazards": ["cloud.r-project.org"],  # only to install the R packages; computing needs no network
}
# a second source the fetch script switches to when the first is blocked; the skill works if either is reachable
FALLBACK = {
    "chirps-rainfall": ["data.chc.ucsb.edu"],
    "chirts-temperature": ["data.chc.ucsb.edu"],
}
# one data chunk per store that redirects downloads to other hosts, such as Hugging Face; the check follows it to name them
FOLLOW = {
    "chirts-temperature": ["https://huggingface.co/datasets/CGIAR-CDH/chirts-era5-daily/resolve/main/chirts-era5-daily.zarr/Tmax/c/0/0/0"],
    "soilgrids-soil": ["https://huggingface.co/datasets/CGIAR-CDH/soilgrids-v2-1km/resolve/4e1f8cf7094f35daf62d2b527a5eb4ad3bdf769b/soilgrids-v2-1km.zarr/clay/c/0/22/54"],
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # hand back each 3xx so its Location can be read
        return None


def blocked(host: str) -> str | None:
    """Why the host is out of reach, or None. Any HTTP answer, even 403 or 404, means the host is reachable."""
    try:
        urllib.request.urlopen(urllib.request.Request(f"https://{host}/", method="HEAD"), timeout=20)
    except urllib.error.HTTPError:
        return None
    except OSError as exc:
        return str(getattr(exc, "reason", exc))
    return None


def redirect_hosts(url: str) -> list[str]:
    """Each host a download is sent on to, hop by hop. A host that does not answer ends the chain and is still listed."""
    hosts, opener = [], urllib.request.build_opener(NoRedirect)
    for _ in range(5):  # real chains are one or two hops; this stops a loop
        try:
            opener.open(urllib.request.Request(url, method="HEAD"), timeout=20)
        except urllib.error.HTTPError as exc:
            if location := exc.headers.get("Location"):
                url = urljoin(url, location)
                hosts.append(urlsplit(url).hostname)
                continue
        except OSError:
            pass
        break
    return list(dict.fromkeys(hosts))


if __name__ == "__main__":
    skills = sys.argv[1:] or [s for s in NEEDS if s != "packages"]
    if unknown := set(skills) - set(NEEDS):
        sys.exit(f"unknown skill {sorted(unknown)}; choose from {', '.join(s for s in NEEDS if s != 'packages')}")
    print(f"uv: {shutil.which('uv') or 'not found, see https://docs.astral.sh/uv/getting-started/installation/'}")
    if sys.version_info < (3, 12):
        print(f"python {sys.version.split()[0]}: older than 3.12, so uv will also download Python from github.com")
    failed = []
    for need in ["packages", *skills]:
        results = {h: blocked(h) for h in NEEDS[need]}
        if need in FOLLOW and not any(results.values()):  # redirects can only be followed once the store's host answers
            for url in FOLLOW[need]:
                results |= {h: blocked(h) for h in redirect_hosts(url) if h not in results}
        backup = {h: blocked(h) for h in FALLBACK.get(need, [])}
        for host, why in (results | backup).items():
            print(f"{'BLOCKED' if why else 'ok':8}{need:20}{host}{' (fallback)' if host in backup else ''}{f'  ({why})' if why else ''}")
        if any(results.values()) and (not backup or any(backup.values())):
            failed += [h for h, why in (results | backup).items() if why]
        elif any(results.values()):
            print(f"{'':8}{need:20}only the slow fallback, with --chc; the environment-data MCP server is faster if connected")
    if failed:
        print(f"\nThis network blocks {len(failed)} host(s). Allow them, or run the fetch on a machine with open internet:")
        sys.exit("\n".join(failed))
    print("\nAll hosts reachable.")

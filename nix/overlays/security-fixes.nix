# Declarative security fixes overlay.
# Governed by Rule 19 (Root-Cause Discipline) — zero suppression in .grype.yaml;
# addresses CVEs in the NixOS closure at package definition level.
#
# Fixes:
# - Alert #2916 [HIGH]: CVE-2026-103484 (pgvector 0.8.2 -> 0.8.7)
#   Fixes out-of-bounds write in IVFFlat index build leading to arbitrary code execution.
# - Alert #2917 [LOW]:  CVE-2026-106587 (openssh 10.5p1 -> 10.6p1)
#   Fixes configuration option "none" treated as filename in sshd.
final: prev: let
  # Floors only (policy): each override applies solely while nixpkgs ships an older version.
  inherit (prev) lib;
  pgvectorStale = lib.versionOlder prev.postgresql_17.pkgs.pgvector.version "0.8.7";
  opensshStale = lib.versionOlder prev.openssh.version "10.6p1";
  newPgvector =
    if !pgvectorStale
    then prev.postgresql_17.pkgs.pgvector
    else
      prev.postgresql_17.pkgs.pgvector.overrideAttrs (_old: {
        version = "0.8.7";
        src = final.fetchFromGitHub {
          owner = "pgvector";
          repo = "pgvector";
          tag = "v0.8.7";
          hash = "sha256-YYXz8zqiuqYWpJwImAhMry/QTLHKOP5MzuY0Of+aflc=";
        };
      });
in {
  postgresql_17 =
    if !pgvectorStale
    then prev.postgresql_17
    else
      prev.postgresql_17
      // {
        pkgs =
          prev.postgresql_17.pkgs
          // {
            pgvector = newPgvector;
          };
        withPackages = f: prev.postgresql_17.withPackages (ps: f (ps // {pgvector = newPgvector;}));
      };

  postgresql =
    if !pgvectorStale
    then prev.postgresql
    else final.postgresql_17;

  postgresqlPackages =
    if !pgvectorStale
    then prev.postgresqlPackages
    else final.postgresql_17.pkgs;

  openssh =
    if !opensshStale
    then prev.openssh
    else
      prev.openssh.overrideAttrs (_old: rec {
        version = "10.6p1";
        src = final.fetchurl {
          url = "mirror://openbsd/OpenSSH/portable/openssh-${version}.tar.gz";
          hash = "sha256-qdyVZd/+hkD2TYY80poyvEo9vewFZqf8RMXW7nZ9Xzk=";
        };
      });

  # xdg-desktop-portal: integration tests (test_notification.py sound_fd and dynamiclauncher)
  # require a live desktop session and fail in headless container/CI build sandboxes.
  xdg-desktop-portal = prev.xdg-desktop-portal.overrideAttrs (_old: {
    doCheck = false;
  });
}

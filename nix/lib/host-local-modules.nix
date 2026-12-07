# Which host-local override module (gitignored deploy-options.local.nix) a host evaluation imports.
# hostLocalSrc (flake input `hostLocal`, overridden by aq-deploy-current) wins over the in-tree file,
# so a git-pinned build and a path: build of the same checkout apply the same module exactly once.
{
  hostLocalSrc,
  hostName,
  inTreeLocalPath,
}: let
  fromInput = hostLocalSrc + "/${hostName}/deploy-options.local.nix";
in
  if builtins.pathExists fromInput
  then [fromInput]
  else if builtins.pathExists inTreeLocalPath
  then [inTreeLocalPath]
  else []

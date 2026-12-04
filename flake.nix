{
  description = "Shared AI agent configuration";

  inputs.mattpocock-skills = {
    url = "github:mattpocock/skills";
    flake = false;
  };

  outputs = { self, mattpocock-skills }: {
    homeManagerModules.default = import ./home-manager.nix { inherit mattpocock-skills; };
  };
}

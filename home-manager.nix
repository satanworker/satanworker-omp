{ mattpocock-skills }:
{ config, lib, pkgs, ... }:

let
  ompCfg = config.satanworker.omp;
  claudeCfg = config.satanworker.claude;
  machineConfig = (pkgs.formats.yaml { }).generate "omp-machine-config.yml" ompCfg.overrides;
  # Stable symlinks, not store paths: shells started before a switch still load
  # the new config the next time omp starts in them.
  configFiles =
    [ "${config.home.homeDirectory}/.omp/agent/shared-config.yml" ]
    ++ lib.optional (ompCfg.overrides != { }) "${config.home.homeDirectory}/.omp/agent/machine-config.yml";
  overlayPaths = lib.concatStringsSep ":" configFiles;
  engineeringSkills = "${mattpocock-skills}/skills/engineering";
in
{
  options.satanworker.omp = {
    enable = lib.mkEnableOption "shared Oh My Pi configuration";

    overrides = lib.mkOption {
      type = lib.types.attrs;
      default = { };
      description = "Machine-specific OMP settings layered over the shared configuration";
    };

    packages = lib.mkOption {
      type = lib.types.attrsOf (lib.types.nullOr lib.types.package);
      description = ''
        Language servers and tools OMP uses, by name. Set a shared entry to
        null to drop it on one machine; add entries for machine-only tools.
      '';
    };

    dav = lib.mkOption {
      type = lib.types.attrsOf lib.types.str;
      description = ''
        ~/.config/dav.json for the `dav` CLI (skills/caldav): url, user, home,
        password_command. Defaults suit a Mac on the tailnet with the `omp`
        password in the login keychain; override single keys per machine.
      '';
    };
  };

  options.satanworker.claude = {
    enable = lib.mkEnableOption "shared Claude Code configuration";

    command = lib.mkOption {
      type = lib.types.str;
      default = "claude";
      description = "Claude Code executable used during activation";
    };
  };

  config = lib.mkMerge [
    (lib.mkIf ompCfg.enable {
      satanworker.omp.packages = lib.mapAttrs (_: lib.mkDefault) {
        inherit (pkgs)
          gopls
          typescript
          typescript-language-server
          tailwindcss-language-server
          vscode-langservers-extracted;
        schema-diagram = pkgs.callPackage ./tools/schema-diagram { };
        dav = pkgs.callPackage ./tools/dav { };
        # Engine behind the semantic_search tool (extensions/semantic-search.ts).
        colgrep = pkgs.callPackage ./tools/colgrep { };
      };
      satanworker.omp.dav = lib.mapAttrs (_: lib.mkDefault) {
        url = "https://dav.tail0bf53b.ts.net/";
        user = "omp";
        home = "dima";
        password_command = "security find-generic-password -s dav.tail0bf53b.ts.net -a omp -w";
      };
      xdg.configFile."dav.json".text = builtins.toJSON ompCfg.dav;
      home.packages = lib.filter (p: p != null) (lib.attrValues ompCfg.packages);
      home.sessionVariables.PI_CONFIG_FILES = overlayPaths;
      home.file.".omp/agent/shared-config.yml".source = ./config.yml;
      home.file.".omp/agent/machine-config.yml" = lib.mkIf (ompCfg.overrides != { }) { source = machineConfig; };
      home.file.".omp/agent/agents/grok-research.md".source = ./agents/grok-research.md;
      home.file.".omp/agent/AGENTS.md".source = ./AGENTS.md;
      home.file.".omp/agent/extensions/x-search.ts".source = ./extensions/x-search.ts;
      # force: the Mac's activation script used to leave its own symlink here.
      home.file.".omp/agent/extensions/semantic-search.ts" = {
        source = ./extensions/semantic-search.ts;
        force = true;
      };
      home.file.".omp/agent/skills/schema-diagram/SKILL.md".source = ./skills/schema-diagram/SKILL.md;
      home.file.".omp/agent/skills/caldav/SKILL.md".source = ./skills/caldav/SKILL.md;
      xdg.configFile."fish/conf.d/10-satanworker-omp.fish".text = ''
        set -gx PI_CONFIG_FILES ${lib.escapeShellArg overlayPaths}
        # OMP turns images off when HERDR_ENV=1; herdr passes Kitty graphics through.
        if test "$HERDR_ENV" = 1
          set -gx PI_FORCE_IMAGE_PROTOCOL kitty
        end
      '';
    })

    (lib.mkIf ompCfg.enable {
      # Every skill dir in mattpocock/skills/skills/engineering, pinned by flake.lock,
      # plus grilling from productivity: grill-with-docs runs it.
      home.file = lib.mapAttrs' (name: _: lib.nameValuePair ".omp/agent/skills/${name}" {
        source = "${engineeringSkills}/${name}";
      }) (lib.filterAttrs (_: type: type == "directory") (builtins.readDir engineeringSkills)) // {
        ".omp/agent/skills/grilling".source = "${mattpocock-skills}/skills/productivity/grilling";
      };
    })

    (lib.mkIf claudeCfg.enable {
      home.activation.installClaudePonytail = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
        claude=${lib.escapeShellArg claudeCfg.command}
        export PATH="${pkgs.git}/bin:${pkgs.nodejs_24}/bin:$PATH"

        if ! "$claude" plugin marketplace list --json \
          | ${pkgs.jq}/bin/jq -e '.[] | select(.name == "ponytail")' >/dev/null; then
          "$claude" plugin marketplace add --scope user DietrichGebert/ponytail
        fi

        if ! "$claude" plugin list --json \
          | ${pkgs.jq}/bin/jq -e '.[] | select(.id == "ponytail@ponytail" and .enabled == true)' >/dev/null; then
          "$claude" plugin install --scope user --yes ponytail@ponytail
        fi
      '';
    })
  ];
}

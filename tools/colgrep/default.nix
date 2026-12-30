{
  lib,
  stdenv,
  stdenvNoCC,
  fetchurl,
  autoPatchelfHook,
  makeWrapper,
  onnxruntime,
  openssl,
}:

let
  # To bump: change version, then take each hash from the `.sha256` file next to
  # the release asset (`nix hash convert --hash-algo sha256 --to sri <hex>`).
  version = "1.8.5";
  sources = {
    aarch64-darwin = {
      target = "aarch64-apple-darwin";
      hash = "sha256-LNATyCCmup1AZsWM5+a3XqYU3XepoYqIg24AXx7xJrw=";
    };
    aarch64-linux = {
      target = "aarch64-unknown-linux-gnu";
      hash = "sha256-kMy0EyyjTFICyj2XieciRG3+2Fs75iRzIe5V4akJ80s=";
    };
    x86_64-linux = {
      target = "x86_64-unknown-linux-gnu";
      hash = "sha256-Uy4dpzn2tdSJza79IMWRj6G7D/n0VsiQmOtJpjea4gU=";
    };
  };
  source = sources.${stdenv.hostPlatform.system};
  inherit (stdenv.hostPlatform) isLinux;
in
stdenvNoCC.mkDerivation {
  pname = "colgrep";
  inherit version;

  src = fetchurl {
    url = "https://github.com/lightonai/next-plaid/releases/download/v${version}/colgrep-${source.target}.tar.xz";
    inherit (source) hash;
  };

  nativeBuildInputs = lib.optionals isLinux [ autoPatchelfHook makeWrapper ];
  buildInputs = lib.optionals isLinux [ stdenv.cc.cc.lib openssl ];

  installPhase = ''
    runHook preInstall

    install -Dm755 colgrep $out/bin/colgrep
    install -Dm644 LICENSE $out/share/licenses/colgrep/LICENSE

    runHook postInstall
  '';

  # colgrep fetches a generic ONNX Runtime build on first use; on NixOS that
  # build cannot load, so point it at the nixpkgs one.
  postFixup = lib.optionalString isLinux ''
    wrapProgram $out/bin/colgrep --set-default ORT_DYLIB_PATH ${onnxruntime}/lib/libonnxruntime.so
  '';

  meta = {
    description = "Local semantic code search: late-interaction embeddings fused with a keyword index";
    homepage = "https://github.com/lightonai/next-plaid";
    license = lib.licenses.asl20;
    mainProgram = "colgrep";
    platforms = lib.attrNames sources;
  };
}

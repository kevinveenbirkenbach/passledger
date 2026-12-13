{
  description = "passledger";
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  outputs = { self, nixpkgs }:
  let
    system = "x86_64-linux";
    pkgs = import nixpkgs { inherit system; };
  in {
    packages.${system}.default = pkgs.python3Packages.buildPythonApplication {
      pname = "passledger";
      version = "0.1.2";
      pyproject = true;
      src = ./.;
      build-system = [ pkgs.python3Packages.setuptools ];
      makeWrapperArgs = [ "--prefix" "PATH" ":" "${pkgs.git}/bin" ];
    };
    devShells.${system}.default = pkgs.mkShell {
      packages = [ (pkgs.python3.withPackages (ps: [ ps.pytest ])) pkgs.ruff pkgs.git ];
    };
  };
}

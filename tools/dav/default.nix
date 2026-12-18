{ writers, python3Packages }:

writers.writePython3Bin "dav" {
  libraries = [ python3Packages.caldav python3Packages.python-dateutil ];
  flakeIgnore = [ "E501" ];
} (builtins.readFile ./dav.py)

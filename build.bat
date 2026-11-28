@echo off
rem Build bench.exe with MinGW-w64 gcc (see README.md)
gcc -O2 -o bench.exe bench.c
if errorlevel 1 (
  echo BUILD FAILED - is gcc installed and on PATH? Try: gcc --version
) else (
  echo Build OK
  bench.exe version
)
